from unittest.mock import patch, call

from scheduler import run_pipeline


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
    _noop = (0, [])
    with patch('scheduler.run_scrape', return_value=beckers_return) as m_scrape, \
         patch('scheduler.kff_run_monitor', return_value=kff_return) as m_kff, \
         patch('scheduler.cigna_run_monitor', return_value=cigna_return) as m_cigna, \
         patch('scheduler.sutter_run_monitor', return_value=sutter_return) as m_sutter, \
         patch('scheduler.uc_davis_run_monitor', return_value=_noop), \
         patch('scheduler.ucsd_run_monitor', return_value=_noop), \
         patch('scheduler.uci_health_run_monitor', return_value=_noop), \
         patch('scheduler.ucla_health_run_monitor', return_value=_noop), \
         patch('scheduler.ucsf_run_monitor', return_value=_noop), \
         patch('scheduler.sharp_run_monitor', return_value=_noop), \
         patch('scheduler.scripps_run_monitor', return_value=_noop), \
         patch('scheduler.providence_run_monitor', return_value=_noop), \
         patch('scheduler.hoag_run_monitor', return_value=_noop), \
         patch('scheduler.john_muir_run_monitor', return_value=_noop), \
         patch('scheduler.run_triage', return_value=triage_return) as m_triage, \
         patch('scheduler.run_summarizer', return_value=summarizer_return) as m_summ, \
         patch('scheduler.send_alerts', return_value=discord_return) as m_discord, \
         patch('scheduler.send_no_alerts', return_value=no_discord_return) as m_no_discord, \
         patch('scheduler.post_health_check') as m_health_check, \
         patch('scheduler.fetch_verdicts_for_articles', return_value=[]) as m_fetch_verdicts:
        run_pipeline()
        return m_scrape, m_kff, m_cigna, m_sutter, m_triage, m_summ, m_discord, m_no_discord, m_health_check, m_fetch_verdicts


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
    assert m_health_check.call_count == 14   # once per source
    assert m_fetch.call_count == 14          # once per source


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
    _noop = (0, [])
    with patch('scheduler.run_scrape', return_value=(10, [1])), \
         patch('scheduler.kff_run_monitor', return_value=(20, [])), \
         patch('scheduler.cigna_run_monitor', return_value=(30, [])), \
         patch('scheduler.sutter_run_monitor', return_value=(40, [])), \
         patch('scheduler.uc_davis_run_monitor', return_value=_noop), \
         patch('scheduler.ucsd_run_monitor', return_value=_noop), \
         patch('scheduler.uci_health_run_monitor', return_value=_noop), \
         patch('scheduler.ucla_health_run_monitor', return_value=_noop), \
         patch('scheduler.ucsf_run_monitor', return_value=_noop), \
         patch('scheduler.sharp_run_monitor', return_value=_noop), \
         patch('scheduler.scripps_run_monitor', return_value=_noop), \
         patch('scheduler.providence_run_monitor', return_value=_noop), \
         patch('scheduler.hoag_run_monitor', return_value=_noop), \
         patch('scheduler.john_muir_run_monitor', return_value=_noop), \
         patch('scheduler.run_triage', side_effect=lambda *a, **k: call_order.append('triage') or [1]) as m_triage, \
         patch('scheduler.run_summarizer', return_value=[]), \
         patch('scheduler.send_alerts', return_value=0), \
         patch('scheduler.send_no_alerts', return_value=0), \
         patch('scheduler.fetch_verdicts_for_articles', return_value=[]), \
         patch('scheduler.post_health_check', side_effect=lambda *a, **k: call_order.append('health_check')):
        run_pipeline()

    triage_pos = call_order.index('triage')
    first_hc_pos = next(i for i, v in enumerate(call_order) if v == 'health_check')
    assert triage_pos < first_hc_pos
