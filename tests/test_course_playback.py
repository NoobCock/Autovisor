import unittest
from unittest.mock import AsyncMock, patch

from modules.course_playback import (
    learn_lesson,
    review_lesson,
    wait_for_video_change,
)
from modules.lesson_navigation import LEGACY_CATALOG, WISDOM_CATALOG


class _Config:
    limitMaxTime = 0


class _Logger:
    def __init__(self):
        self.events = []

    def warn(self, *_args, **_kwargs):
        pass

    def debug(self, *_args, **_kwargs):
        pass

    def event(self, name, **fields):
        self.events.append((name, fields))

    def debug_throttled(self, *_args, **_kwargs):
        pass


class _FakePage:
    def __init__(self):
        self.closed = False
        self.seek_calls = []

    def is_closed(self):
        return self.closed

    async def wait_for_timeout(self, _ms):
        pass

    async def evaluate(self, _script, arg=None):
        if isinstance(arg, list) and len(arg) == 2:
            self.seek_calls.append(arg[1])
        return None


class CoursePlaybackTests(unittest.IsolatedAsyncioTestCase):
    @patch(
        "modules.course_playback._wait_for_duration",
        new_callable=AsyncMock,
        return_value=(None, 7.5),
    )
    async def test_invalid_metadata_fails_learning_with_three_part_result(self, _wait):
        result = await learn_lesson(
            object(), 0, 0, object(), WISDOM_CATALOG, _Config(), _Logger()
        )
        self.assertEqual(result, (7.5, False, False))

    @patch(
        "modules.course_playback._wait_for_duration",
        new_callable=AsyncMock,
        return_value=(None, 7.5),
    )
    async def test_invalid_metadata_fails_review_with_three_part_result(self, _wait):
        result = await review_lesson(object(), 0, 0, _Config(), _Logger())
        self.assertEqual(result, (7.5, False, False))

    async def test_learn_lesson_refreshes_stale_longer_duration_and_retries_at_real_end(self):
        page = _FakePage()
        logger = _Logger()
        # 复现 Log16/Log17/Log19: 刚切课时读到上一课 336.3s, 真正课时只有 217.5s
        video_states = iter(
            [
                (307.0, 336.3, False),
                (5.0, 217.5, False),
                (217.5, 217.5, True),
                (217.5, 217.5, True),  # 3s 后复查仍在末尾
                (160.0, 217.5, False),
            ]
        )
        progresses = iter([0, 2, 64, 64, 100])

        with (
            patch(
                "modules.course_playback._wait_for_duration",
                AsyncMock(return_value=(336.3, 0.0)),
            ),
            patch(
                "modules.course_playback._get_video_state",
                AsyncMock(side_effect=lambda _p: next(video_states)),
            ),
            patch(
                "modules.course_playback.lesson_progress",
                AsyncMock(side_effect=lambda _l, _c: next(progresses)),
            ),
            patch(
                "modules.course_playback.wait_for_lesson_completion",
                AsyncMock(return_value=True),
            ),
            patch("modules.course_playback.has_visible_verification", AsyncMock(return_value=False)),
            patch("modules.course_playback.dismiss_ai_assistant_popup", AsyncMock(return_value=False)),
            patch("modules.course_playback.has_visible_element", AsyncMock(return_value=False)),
            patch("modules.course_playback.show_course_progress"),
            patch("modules.course_playback.asyncio.sleep", AsyncMock()),
        ):
            paused, completed, reached_limit = await learn_lesson(
                page, 0, 0, object(), LEGACY_CATALOG, _Config(), logger
            )

        self.assertEqual(paused, 0.0)
        self.assertTrue(completed)
        self.assertFalse(reached_limit)
        # 第一次 seek 是对齐 0%, 第二次上报重试必须按真实 217.5s * 64% = 139.2s 计算
        self.assertEqual(len(page.seek_calls), 2)
        self.assertAlmostEqual(page.seek_calls[1], 217.5 * 0.64, places=1)
        self.assertTrue(any(name == "视频元数据更新" for name, _ in logger.events))

    async def test_learn_lesson_refreshes_stale_shorter_duration_without_premature_end(self):
        page = _FakePage()
        logger = _Logger()
        video_states = iter(
            [
                (10.0, 600.0, False),
                (210.0, 600.0, False),
            ]
        )
        progresses = iter([1, 35, 100])

        with (
            patch(
                "modules.course_playback._wait_for_duration",
                AsyncMock(return_value=(200.0, 0.0)),
            ),
            patch(
                "modules.course_playback._get_video_state",
                AsyncMock(side_effect=lambda _p: next(video_states)),
            ),
            patch(
                "modules.course_playback.lesson_progress",
                AsyncMock(side_effect=lambda _l, _c: next(progresses)),
            ),
            patch(
                "modules.course_playback.wait_for_lesson_completion",
                AsyncMock(return_value=True),
            ),
            patch("modules.course_playback.has_visible_verification", AsyncMock(return_value=False)),
            patch("modules.course_playback.dismiss_ai_assistant_popup", AsyncMock(return_value=False)),
            patch("modules.course_playback.has_visible_element", AsyncMock(return_value=False)),
            patch("modules.course_playback.show_course_progress"),
            patch("modules.course_playback.asyncio.sleep", AsyncMock()),
        ):
            _, completed, _ = await learn_lesson(
                page, 0, 0, object(), LEGACY_CATALOG, _Config(), logger
            )

        self.assertTrue(completed)
        self.assertEqual(page.seek_calls, [])

    async def test_review_lesson_updates_stale_duration_and_completes_at_real_end(self):
        page = _FakePage()
        logger = _Logger()
        video_states = iter(
            [
                (5.0, 180.0, False),
                (180.0, 180.0, True),
            ]
        )

        with (
            patch(
                "modules.course_playback._wait_for_duration",
                AsyncMock(return_value=(360.0, 0.0)),
            ),
            patch("modules.course_playback.run_on", AsyncMock(return_value=None)),
            patch(
                "modules.course_playback._get_video_state",
                AsyncMock(side_effect=lambda _p: next(video_states)),
            ),
            patch("modules.course_playback.has_visible_verification", AsyncMock(return_value=False)),
            patch("modules.course_playback.dismiss_ai_assistant_popup", AsyncMock(return_value=False)),
            patch("modules.course_playback.has_visible_element", AsyncMock(return_value=False)),
            patch(
                "modules.course_playback.FusionAdapter.skip_blocking_quizzes",
                AsyncMock(return_value=False),
            ),
            patch("modules.course_playback.show_course_progress"),
            patch("modules.course_playback.asyncio.sleep", AsyncMock()),
        ):
            _, completed, reached_limit = await review_lesson(
                page, 0, 0, _Config(), logger
            )

        self.assertTrue(completed)
        self.assertFalse(reached_limit)
        self.assertTrue(any(name == "视频元数据更新" for name, _ in logger.events))

    async def test_wait_for_video_change_polls_until_src_or_duration_changes(self):
        page = _FakePage()
        identities = iter(
            [
                ("https://cdn/lesson5.mp4", 525.5),
                ("https://cdn/lesson5.mp4", 525.5),
                ("https://cdn/lesson6.mp4", 395.0),
            ]
        )
        get_id = AsyncMock(side_effect=lambda _p: next(identities))
        with (
            patch("modules.course_playback.get_video_identity", get_id),
            patch("modules.course_playback.asyncio.sleep", AsyncMock()),
        ):
            await wait_for_video_change(
                page, ("https://cdn/lesson5.mp4", 525.5), timeout_s=5.0
            )
        self.assertEqual(get_id.await_count, 3)


if __name__ == "__main__":
    unittest.main()
