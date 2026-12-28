from datetime import date

from wealthtracker.domain.reminders import (
    CREDIT_CARD_BILL_REMINDER_DAYS,
    EMI_REMINDER_WINDOW_DAYS,
    MATURITY_REMINDER_DAYS,
    PREMIUM_REMINDER_DAYS,
    credit_card_bill_reminder_window,
    emi_reminder_window,
    matching_window,
    month_period,
)


def test_reminder_windows_match_exact_days_before_only():
    assert EMI_REMINDER_WINDOW_DAYS == 3
    assert PREMIUM_REMINDER_DAYS == (30, 7, 1)
    assert MATURITY_REMINDER_DAYS == (30, 7, 1)

    for days in (30, 7, 1):
        assert matching_window(days, PREMIUM_REMINDER_DAYS) == days
        assert matching_window(days, MATURITY_REMINDER_DAYS) == days
    for days in (31, 29, 8, 6, 2, 0, -1):
        assert matching_window(days, PREMIUM_REMINDER_DAYS) is None
    for days in (3, 2, 0, -1, -5):
        assert matching_window(days, PREMIUM_REMINDER_DAYS) is None


def test_emi_window_catches_up_and_covers_overdue_with_stable_marker():
    for days in (3, 2, 1, 0, -1, -10):
        assert emi_reminder_window(days) == 3
    for days in (4, 5, 30):
        assert emi_reminder_window(days) is None


def test_credit_card_bill_window_covers_exact_days_and_due_or_overdue():
    assert CREDIT_CARD_BILL_REMINDER_DAYS == (30, 7, 1)
    for days in (30, 7, 1):
        assert credit_card_bill_reminder_window(days) == days
    for days in (0, -1, -15):
        assert credit_card_bill_reminder_window(days) == 0
    for days in (31, 29, 8, 6, 2):
        assert credit_card_bill_reminder_window(days) is None


def test_month_period_marker():
    assert month_period(date(2026, 1, 15)) == "2026-01"
    assert month_period(date(2026, 12, 31)) == "2026-12"
