"""Cutting an ordered list into stretches."""
from itertools import groupby, pairwise


def runs_where(items, test):
    """[(test result, [items])]: one entry per stretch of neighboring items that give the same test result."""
    stretches = groupby(items, key=test)
    runs = [(result, list(stretch)) for result, stretch in stretches]
    return runs


def groups(items, test):
    """Like runs_where, without the test results: one list per stretch."""
    stretches = [stretch for _, stretch in runs_where(items, test)]
    return stretches


def consecutive_runs(numbers):
    """The numbers in order, cut where one is not the previous + 1: [3, 4, 5, 9, 10] -> [[3, 4, 5], [9, 10]]."""
    ordered = sorted(numbers)
    cuts = [0, *(k for k in range(1, len(ordered)) if ordered[k] != ordered[k - 1] + 1), len(ordered)]
    runs = [ordered[start:end] for start, end in pairwise(cuts) if start < end]
    return runs
