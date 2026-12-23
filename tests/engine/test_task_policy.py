"""task_policy 纯函数的边界测试。"""

import unittest

from runtime.task_policy import can_split, classify_error


class ClassifyErrorTests(unittest.TestCase):
    def test_whitelisted_groups(self):
        expected = {
            "correct": (
                "invalid_arguments",
                "invalid_json",
                "division_by_zero",
                "validation_error",
            ),
            "transient": (
                "weather_unavailable",
                "network_error",
                "timeout",
            ),
            "clarify": (
                "city_required",
                "ambiguous_city",
                "missing_city",
            ),
            "stop": (
                "intent_mismatch",
                "permission_denied",
                "permission_error",
                "unknown_error",
                "uncertain_write",
                "write_uncertain",
            ),
            "split": ("task_too_complex",),
        }
        for category, codes in expected.items():
            for code in codes:
                with self.subTest(code=code):
                    self.assertEqual(classify_error(code), category)

    def test_unknown_or_malformed_codes_stop(self):
        for code in (
            "",
            "unknown_error",
            "brand_new_error",
            "TASK_TOO_COMPLEX",
            " task_too_complex ",
            "task_too_complex_v2",
            None,
            42,
        ):
            with self.subTest(code=code):
                self.assertEqual(classify_error(code), "stop")

    def test_only_task_too_complex_splits(self):
        samples = (
            "invalid_arguments",
            "invalid_json",
            "division_by_zero",
            "weather_unavailable",
            "city_required",
            "ambiguous_city",
            "intent_mismatch",
            "permission_denied",
            "unknown_error",
            "uncertain_write",
        )
        for code in samples:
            with self.subTest(code=code):
                self.assertNotEqual(classify_error(code), "split")
        self.assertEqual(classify_error("task_too_complex"), "split")


class CanSplitTests(unittest.TestCase):
    def test_defaults_allow_a_small_split(self):
        self.assertTrue(can_split(0, 0, 2))
        self.assertTrue(can_split(0, 0, 20))
        self.assertTrue(can_split(2, 18, 2))

    def test_depth_boundary(self):
        self.assertTrue(can_split(2, 0, 2, max_depth=3))
        self.assertFalse(can_split(3, 0, 2, max_depth=3))
        self.assertFalse(can_split(4, 0, 2, max_depth=3))
        self.assertFalse(can_split(0, 0, 2, max_depth=0))
        self.assertTrue(can_split(0, 0, 2, max_depth=1))

    def test_total_boundary_and_children_minimum(self):
        self.assertTrue(can_split(0, 18, 2, max_tasks=20))
        self.assertFalse(can_split(0, 19, 2, max_tasks=20))
        self.assertFalse(can_split(0, 25, 2, max_tasks=20))
        self.assertFalse(can_split(0, 0, 2, max_tasks=1))
        self.assertFalse(can_split(0, 0, 2, max_tasks=0))
        self.assertFalse(can_split(0, 0, 1))
        self.assertFalse(can_split(0, 0, 0))
        self.assertTrue(can_split(0, 0, 3))

    def test_negative_values_are_rejected(self):
        base = {"depth": 0, "total": 0, "children": 2}
        cases = (
            {"depth": -1},
            {"total": -1},
            {"children": -1},
            {"max_depth": -1},
            {"max_tasks": -1},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assertFalse(can_split(**{**base, **overrides}))

    def test_booleans_and_non_integers_are_rejected(self):
        base = {"depth": 0, "total": 0, "children": 2}
        bad_values = (True, False, 1.0, 2.5, "2", None)
        for value in bad_values:
            cases = (
                {"depth": value},
                {"total": value},
                {"children": value},
                {"max_depth": value},
                {"max_tasks": value},
            )
            for overrides in cases:
                with self.subTest(value=value, overrides=overrides):
                    self.assertFalse(can_split(**{**base, **overrides}))


if __name__ == "__main__":
    unittest.main()
