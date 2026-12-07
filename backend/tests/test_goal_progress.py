from datetime import date

from daymark.goal_progress import project_goal


def test_forecast_accounts_for_zero_and_negative_months():
    today = date(2027, 1, 15)
    assert project_goal(100_000, today, [20_000])["status"] == "insufficient"
    assert project_goal(100_000, today, [20_000, -20_000])["status"] == "flat"
    result = project_goal(100_000, today, [0, 20_000, 10_000])
    assert result["monthlyRate"] == 10_000 and result["expectedOn"] == date(2027, 11, 1)
    assert project_goal(0, today, [])["status"] == "funded"
    assert project_goal(0, today, [], funding_gap=True)["status"] == "funding-gap"
    assert project_goal(100_000, today, [0, 1])["status"] == "far"
