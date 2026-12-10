import unittest

from modules.lesson_navigation import (
    AI_STUDY_CATALOG,
    FUSION_CATALOG,
    HIKE_CATALOG,
    MOOC_CATALOG,
    LEGACY_CATALOG,
    WISDOM_CATALOG,
    WISDOM_MOOC_CATALOG,
    catalog_candidates,
    has_class,
    parse_progress_value,
)


class LessonNavigationTests(unittest.TestCase):
    def test_current_wisdom_selectors_match_live_catalog(self):
        self.assertEqual(WISDOM_CATALOG.item, ".child-info.hasvideo")
        self.assertEqual(WISDOM_CATALOG.active, ".child-info.hasvideo.current")
        self.assertEqual(WISDOM_CATALOG.finish, ".child-check")
        self.assertEqual(WISDOM_CATALOG.progress_attribute, "aria-valuenow")

    def test_catalog_url_hints_only_change_detection_priority(self):
        self.assertIs(
            catalog_candidates("https://fusioncourseh5.zhihuishu.com/x")[0],
            FUSION_CATALOG,
        )
        self.assertIs(
            catalog_candidates(
                "https://fusioncourseh5.zhihuishu.com/stuStudy/aiStudy?darkMode=1&recruitAndCourseId=abc"
            )[0],
            AI_STUDY_CATALOG,
        )
        self.assertLess(
            catalog_candidates("https://fusioncourseh5.zhihuishu.com/x").index(
                AI_STUDY_CATALOG
            ),
            catalog_candidates("https://fusioncourseh5.zhihuishu.com/x").index(
                LEGACY_CATALOG
            ),
        )
        self.assertEqual(
            catalog_candidates("https://hike.zhihuishu.com/x"),
            (HIKE_CATALOG,),
        )
        self.assertIs(
            catalog_candidates(
                "https://wisdom-mooc.zhihuishu.com/study/index?recruitAndCourseId=4e5a"
            )[0],
            MOOC_CATALOG,
        )
        self.assertIn(
            WISDOM_MOOC_CATALOG,
            catalog_candidates("https://wisdom-mooc.zhihuishu.com/study/index"),
        )
        self.assertIs(
            catalog_candidates("https://studyvideoh5.zhihuishu.com/x")[0],
            WISDOM_CATALOG,
        )

    def test_wisdom_mooc_catalog_uses_leaf_lessons_and_skips_tests(self):
        self.assertEqual(MOOC_CATALOG.name, "wisdom-mooc")
        self.assertIn(".course-catalog .chapter-item", MOOC_CATALOG.item)
        self.assertIn(":not(:has(.chapter-content-second))", MOOC_CATALOG.item)
        self.assertIn(".chapter-content-second", MOOC_CATALOG.item)
        self.assertNotIn("test-box", MOOC_CATALOG.item)
        self.assertEqual(MOOC_CATALOG.finish, ".finish-icon")
        self.assertEqual(MOOC_CATALOG.active_class, "current")
        self.assertTrue(MOOC_CATALOG.needs_expand)
        self.assertTrue(MOOC_CATALOG.handles_ai_exercise)
        self.assertTrue(FUSION_CATALOG.needs_expand)
        self.assertFalse(WISDOM_CATALOG.handles_ai_exercise)

    def test_wisdom_mooc_catalog_covers_nested_lessons(self):
        # 分节容器 .chapter-item 本身不是课时, 真正的课时在其 .chapter-content-second 子节点;
        # 只有不含子节容器的 .chapter-item 才能作为独立课时。
        self.assertIn(".chapter-content-second", WISDOM_MOOC_CATALOG.item)
        self.assertIn(":not(:has(.chapter-content-second))", WISDOM_MOOC_CATALOG.item)
        self.assertEqual(WISDOM_MOOC_CATALOG.active_class, "current")
        self.assertEqual(WISDOM_MOOC_CATALOG.title, ".item-name")
        self.assertTrue(WISDOM_MOOC_CATALOG.needs_expand)
        self.assertTrue(WISDOM_MOOC_CATALOG.handles_ai_exercise)

    def test_ai_study_selectors_exclude_forbid_click_and_use_active_node(self):
        self.assertIn(":not(.forbidClick)", AI_STUDY_CATALOG.item)
        self.assertIn(":has(.resource-box)", AI_STUDY_CATALOG.item)
        self.assertEqual(AI_STUDY_CATALOG.active_class, "activeNode")
        self.assertEqual(AI_STUDY_CATALOG.finish, ".isFinish")
        self.assertEqual(AI_STUDY_CATALOG.progress_attribute, "aria-valuenow")

    def test_progress_parser_clamps_and_rejects_non_finite_values(self):
        cases = {
            None: 0,
            "": 0,
            "69.9": 69,
            "100": 100,
            "101": 100,
            "-3": 0,
            "nan": 0,
            "inf": 0,
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_progress_value(value), expected)

    def test_active_class_is_token_aware(self):
        self.assertTrue(has_class("child-info current cur hasvideo", "current"))
        self.assertFalse(has_class("child-info current-next", "current"))


if __name__ == "__main__":
    unittest.main()
