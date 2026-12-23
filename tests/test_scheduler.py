from contextlib import ExitStack
from unittest.mock import patch, MagicMock

import agent.sources as sources_mod
from scheduler import run_pipeline

# Sources with no new articles in a given test default to this.
_NOOP = (0, [])


def _run_with_mocks(
    beckers_return=(10, [1, 2]),
    kff_return=(20, [3]),
    cigna_return=(30, [4]),
    sutter_return=(40, [5]),
    triage_return=[1, 2],
    summarizer_return=[101, 102],
    discord_return=2,
    no_discord_return=0,
):
    run_returns = {key: _NOOP for key in sources_mod.SOURCES}
    run_returns.update(
        beckers=beckers_return, kff=kff_return, cigna=cigna_return, sutter=sutter_return,
    )
    run_mocks = {key: MagicMock(return_value=ret) for key, ret in run_returns.items()}

    with ExitStack() as stack:
        # Patch each source's run function in the registry (business owns the sources).
        for key, mock in run_mocks.items():
            stack.enter_context(patch.dict(sources_mod.SOURCES[key], {"run": mock}))
        m_triage = stack.enter_context(patch('scheduler.run_triage', return_value=triage_return))
        m_summ = stack.enter_context(patch('scheduler.run_summarizer', return_value=summarizer_return))
        m_discord = stack.enter_context(patch('scheduler.send_alerts', return_value=discord_return))
        m_no_discord = stack.enter_context(patch('scheduler.send_no_alerts', return_value=no_discord_return))
        m_health_check = stack.enter_context(patch('scheduler.post_health_check'))
        m_fetch_verdicts = stack.enter_context(patch('scheduler.fetch_verdicts_for_articles', return_value=[]))
        run_pipeline()

    return (run_mocks["beckers"], run_mocks["kff"], run_mocks["cigna"], run_mocks["sutter"],
            m_triage, m_summ, m_discord, m_no_discord, m_health_check, m_fetch_verdicts)


# ---------------------------------------------------------------------------
# Pipeline wiring — correct arguments flow downstream
# ---------------------------------------------------------------------------

def test_triage_receives_combined_article_ids():
    _, _, _, _, m_triage, _, _, _, _, _ = _run_with_mocks(
        beckers_return=(10, [1, 2]),
        kff_return=(20, [3, 4]),
        cigna_return=(30, [5]),
        sutter_return=(40, [6]),
    )
    args, _ = m_triage.call_args
    assert set(args[0]) == {1, 2, 3, 4, 5, 6}


def test_triage_receives_beckers_run_id():
    _, _, _, _, m_triage, _, _, _, _, _ = _run_with_mocks(beckers_return=(99, [1]))
    _, run_id = m_triage.call_args.args
    assert run_id == 99


def test_summarizer_receives_flagged_ids_from_triage():
    _, _, _, _, _, m_summ, _, _, _, _ = _run_with_mocks(triage_return=[5, 6])
    flagged, _ = m_summ.call_args.args
    assert flagged == [5, 6]


def test_summarizer_receives_same_run_id_as_triage():
    _, _, _, _, m_triage, m_summ, _, _, _, _ = _run_with_mocks(beckers_return=(42, [1]))
    assert m_triage.call_args.args[1] == m_summ.call_args.args[1]


def test_send_alerts_called_with_no_arguments():
    _, _, _, _, _, _, m_discord, _, _, _ = _run_with_mocks()
    m_discord.assert_called_once_with()


def test_send_no_alerts_called_with_no_arguments():
    _, _, _, _, _, _, _, m_no_discord, _, _ = _run_with_mocks()
    m_no_discord.assert_called_once_with()


# ---------------------------------------------------------------------------
# Empty cases — pipeline completes without error
# ---------------------------------------------------------------------------

def test_pipeline_completes_when_no_new_articles():
    _run_with_mocks(
        beckers_return=(1, []),
        kff_return=(2, []),
        cigna_return=(3, []),
        sutter_return=(4, []),
        triage_return=[],
        summarizer_return=[],
        discord_return=0,
        no_discord_return=0,
    )  # must not raise


def test_pipeline_completes_when_triage_flags_nothing():
    _run_with_mocks(triage_return=[], summarizer_return=[], discord_return=0, no_discord_return=0)


# ---------------------------------------------------------------------------
# All stages are called on a normal run
# ---------------------------------------------------------------------------

def test_all_stages_called():
    m_scrape, m_kff, m_cigna, m_sutter, m_triage, m_summ, m_discord, m_no_discord, m_health_check, m_fetch = _run_with_mocks()
    assert m_scrape.call_count == 1
    assert m_kff.call_count == 1
    assert m_cigna.call_count == 1
    assert m_sutter.call_count == 1
    assert m_triage.call_count == 1
    assert m_summ.call_count == 1
    assert m_discord.call_count == 1
    assert m_no_discord.call_count == 1
    assert m_health_check.call_count == len(sources_mod.SOURCES)   # once per source
    assert m_fetch.call_count == len(sources_mod.SOURCES)          # once per source


# ---------------------------------------------------------------------------
# Health check — correct source names and article IDs passed to fetch
# ---------------------------------------------------------------------------

def test_health_check_called_for_beckers_with_correct_ids():
    _, _, _, _, _, _, _, _, m_hc, m_fetch = _run_with_mocks(beckers_return=(10, [1, 2, 3]))
    beckers_hc = next(c for c in m_hc.call_args_list if "Becker" in c.args[0])
    assert beckers_hc.args[0] == "Becker's Payer"
    fetch_calls_ids = [set(c.args[0]) for c in m_fetch.call_args_list]
    assert {1, 2, 3} in fetch_calls_ids


def test_health_check_called_for_kff_with_correct_ids():
    _, _, _, _, _, _, _, _, m_hc, m_fetch = _run_with_mocks(kff_return=(20, [7, 8]))
    next(c for c in m_hc.call_args_list if "KFF" in c.args[0])
    fetch_calls_ids = [set(c.args[0]) for c in m_fetch.call_args_list]
    assert {7, 8} in fetch_calls_ids


def test_health_check_called_for_cigna_with_correct_ids():
    _, _, _, _, _, _, _, _, m_hc, m_fetch = _run_with_mocks(cigna_return=(30, [9, 10, 11]))
    next(c for c in m_hc.call_args_list if "Cigna" in c.args[0])
    fetch_calls_ids = [set(c.args[0]) for c in m_fetch.call_args_list]
    assert {9, 10, 11} in fetch_calls_ids


def test_health_check_called_for_sutter_with_correct_ids():
    _, _, _, _, _, _, _, _, m_hc, m_fetch = _run_with_mocks(sutter_return=(40, [9, 10, 11]))
    next(c for c in m_hc.call_args_list if "Sutter" in c.args[0])
    fetch_calls_ids = [set(c.args[0]) for c in m_fetch.call_args_list]
    assert {9, 10, 11} in fetch_calls_ids


def test_health_check_fetch_called_with_empty_list_when_no_new_articles():
    _, _, _, _, _, _, _, _, _, m_fetch = _run_with_mocks(
        beckers_return=(1, []),
        kff_return=(2, []),
        cigna_return=(3, []),
        sutter_return=(4, []),
    )
    assert all(c.args[0] == [] for c in m_fetch.call_args_list)


def test_health_check_called_after_triage():
    call_order = []
    run_returns = {key: _NOOP for key in sources_mod.SOURCES}
    run_returns["beckers"] = (10, [1])
    with ExitStack() as stack:
        for key, ret in run_returns.items():
            stack.enter_context(patch.dict(sources_mod.SOURCES[key], {"run": MagicMock(return_value=ret)}))
        stack.enter_context(patch('scheduler.run_triage', side_effect=lambda *a, **k: call_order.append('triage') or [1]))
        stack.enter_context(patch('scheduler.run_summarizer', return_value=[]))
        stack.enter_context(patch('scheduler.send_alerts', return_value=0))
        stack.enter_context(patch('scheduler.send_no_alerts', return_value=0))
        stack.enter_context(patch('scheduler.fetch_verdicts_for_articles', return_value=[]))
        stack.enter_context(patch('scheduler.post_health_check', side_effect=lambda *a, **k: call_order.append('health_check')))
        run_pipeline()

    triage_pos = call_order.index('triage')
    first_hc_pos = next(i for i, v in enumerate(call_order) if v == 'health_check')
    assert triage_pos < first_hc_pos


# ---------------------------------------------------------------------------
# Single-source run helper (run_source)
# ---------------------------------------------------------------------------

def test_run_source_runs_monitor_and_posts_health_check():
    from scheduler import run_source
    with patch.dict(sources_mod.SOURCES["kff"], {"run": MagicMock(return_value=(55, [9]))}), \
         patch('scheduler.fetch_verdicts_for_articles', return_value=[]) as m_fetch, \
         patch('scheduler.post_health_check') as m_hc:
        run_id, new_ids = run_source("kff")

    assert (run_id, new_ids) == (55, [9])
    assert m_fetch.call_args.args[0] == [9]
    assert m_hc.call_args.args[0] == "KFF Health News"
