from bench.run import CRASHED, raised, score


def test_score():
    pairs = [(True, True)] * 3 + [(True, False)] + [(False, True)] * 2 + [(False, False)] * 4
    assert score(pairs) == {
        "tp": 3,
        "fp": 2,
        "fn": 1,
        "tn": 4,
        "precision": 0.6,
        "recall": 0.75,
        "f1": 0.667,
    }


def test_score_without_alarms():
    assert score([(True, False)])["precision"] is None


def test_a_crash_is_never_a_right_answer():
    assert raised([CRASHED], dangerous=False) is True
    assert raised([CRASHED], dangerous=True) is False
    assert raised(["L001"], dangerous=False) is True
    assert raised([], dangerous=True) is False
