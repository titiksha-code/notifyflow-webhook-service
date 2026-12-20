from app.matching import matches_pattern, subscription_matches_event


def test_exact_match():
    assert matches_pattern("order.created", "order.created") is True
    assert matches_pattern("order.deleted", "order.created") is False


def test_wildcard_all():
    assert matches_pattern("anything.at.all", "*") is True


def test_prefix_wildcard():
    assert matches_pattern("order.created", "order.*") is True
    assert matches_pattern("order.item.added", "order.*") is True
    assert matches_pattern("payment.succeeded", "order.*") is False


def test_middle_wildcard():
    assert matches_pattern("payment.card.failed", "payment.*.failed") is True
    assert matches_pattern("payment.card.succeeded", "payment.*.failed") is False


def test_subscription_matches_any_pattern():
    patterns = ["order.*", "invoice.paid"]
    assert subscription_matches_event("order.shipped", patterns) is True
    assert subscription_matches_event("invoice.paid", patterns) is True
    assert subscription_matches_event("user.deleted", patterns) is False
