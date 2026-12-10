import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

from playwright.async_api import async_playwright

from modules import ai_popup, tasks
from modules.ai_popup import dismiss_ai_assistant_popup, has_visible_ai_popup


def _find_local_browser() -> tuple[str, str | None] | None:
    if sys.platform == "win32":
        for path in (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        ):
            if os.path.isfile(path):
                return ("msedge" if "msedge" in path.lower() else "chrome", path)
    elif sys.platform == "darwin":
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if os.path.isfile(chrome):
            return ("chrome", chrome)
    return None


_LOCAL_BROWSER = _find_local_browser()


_SCREENSHOT_POPUP_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><style>
body { margin: 0; font-family: sans-serif; }
.video-wrap { width: 800px; height: 450px; }
.el-dialog__wrapper { position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 2000; }
.el-dialog { width: 640px; margin: 40px auto; background: #fff; padding: 20px; position: relative; }
.el-dialog__headerbtn { position: absolute; right: 16px; top: 16px; cursor: pointer; }
.topic-item { padding: 8px; cursor: pointer; }
.btn { display: inline-block; padding: 6px 24px; border: 1px solid #ccc; border-radius: 16px; cursor: pointer; }
</style></head>
<body>
  <div class="video-wrap">
    <video id="v" width="640" height="360"></video>
    <div class="videoArea"></div>
    <div class="chapter-item">1.1 AI助教小智</div>
  </div>
  <div id="playTopic-dialog" class="el-dialog__wrapper dialog-test">
    <div class="el-dialog" role="dialog" aria-label="弹题测验">
      <button class="el-dialog__headerbtn" onclick="window.__headerCloseClicked = true;">×</button>
      <h3>AI助教小智给你出题啦！学习过程中有问题，随时<a href="https://example.com" onclick="window.__linkClicked = true; return false;">点我</a></h3>
      <p>弹题是为了帮助同学们巩固知识点，不会影响到大家作业和考试的成绩。</p>
      <div class="pager"><span class="prev">&lt;</span><span class="cur">1</span><span class="next">&gt;</span></div>
      <div class="topic-title">【单选题】关于分类汇总，叙述正确的是（ ）。</div>
      <ul>
        <li class="topic-item">A. 分类汇总前首先应按分类字段值对记录排序</li>
        <li class="topic-item">B. 分类汇总可能按多个字段分类</li>
        <li class="topic-item">C. 只能对数值型字段分类</li>
        <li class="topic-item">D. 汇总方式只能求和</li>
      </ul>
      <div class="footer">
        <div class="btn" onclick="document.getElementById('playTopic-dialog').style.display='none'; window.__closeClicked = true;">关闭</div>
      </div>
    </div>
  </div>
  <script>
    const v = document.getElementById('v');
    v.play = () => { window.__videoPlayCalled = true; return Promise.resolve(); };
    Object.defineProperty(v, 'paused', { get: () => !window.__videoPlayCalled });
    Object.defineProperty(v, 'ended', { get: () => false });
  </script>
</body>
</html>"""


@unittest.skipIf(_LOCAL_BROWSER is None, "未检测到本地 Edge/Chrome 浏览器")
class AiPopupBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._pw = await async_playwright().start()
        _channel, exe = _LOCAL_BROWSER
        self._browser = await self._pw.chromium.launch(executable_path=exe, headless=True)
        self._context = await self._browser.new_context(viewport={"width": 1280, "height": 800})
        self.page = await self._context.new_page()

    async def asyncTearDown(self):
        await self._context.close()
        await self._browser.close()
        await self._pw.stop()

    async def test_dismisses_xiaozhi_dialog_via_close_button_without_hitting_link(self):
        await self.page.set_content(_SCREENSHOT_POPUP_HTML)
        self.assertTrue(await has_visible_ai_popup(self.page))
        self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))
        flags = await self.page.evaluate(
            "() => ({ close: !!window.__closeClicked, link: !!window.__linkClicked, "
            "header: !!window.__headerCloseClicked, play: !!window.__videoPlayCalled })"
        )
        self.assertTrue(flags["close"])
        self.assertFalse(flags["link"])
        self.assertFalse(flags["header"])
        self.assertTrue(flags["play"])

    async def test_answers_multi_page_popup_when_close_requires_answering(self):
        html = """<!doctype html><html><head><meta charset="utf-8"><style>
        .el-dialog__wrapper { position: fixed; inset: 0; }
        .el-dialog { width: 520px; padding: 20px; background: #fff; }
        .option { padding: 6px; border: 1px solid #ddd; cursor: pointer; }
        .btn { display: inline-block; padding: 6px 20px; cursor: pointer; }
        </style></head><body>
        <div id="playTopic-dialog" class="el-dialog__wrapper">
          <div class="el-dialog">
            <div>AI助教小智给你出题啦！学习过程中有问题，随时点我</div>
            <div>弹题是为了帮助同学们巩固知识点，不会影响到大家作业和考试的成绩。</div>
            <div id="q1">
              <div class="topic-title">【单选题】第1题</div>
              <div class="option" onclick="this.classList.add('is-selected'); window.__q1=true;">A. 选项一</div>
              <div class="option">B. 选项二</div>
            </div>
            <div id="q2" style="display:none">
              <div class="topic-title">【单选题】第2题</div>
              <div class="option" onclick="this.classList.add('is-selected'); window.__q2=true;">A. 选项甲</div>
            </div>
            <button class="btn-next" onclick="document.getElementById('q1').style.display='none'; document.getElementById('q2').style.display='block';">&gt;</button>
            <button class="btn" onclick="if (window.__q1 && window.__q2) document.getElementById('playTopic-dialog').style.display='none';">关闭</button>
          </div>
        </div></body></html>"""
        await self.page.set_content(html)
        self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))

    async def test_ignores_sidebar_trigger_legacy_popup_and_visible_captcha(self):
        html = """<!doctype html><html><head><meta charset="utf-8"><style>
        .sidebar { width: 200px; height: 200px; }
        .yidun_modal { position: fixed; left: 20px; top: 20px; width: 300px; height: 200px; }
        </style></head><body>
        <div class="sidebar">
          <div class="chapter-item">1.1</div>
          <div>AI助教小智</div>
        </div>
        <div class="el-dialog__wrapper">
          <div class="el-dialog" style="width:400px;height:200px;">
            <div class="topic-title">弹题测验</div>
            <div class="topic-item">A. 旧弹题</div>
            <button>关闭</button>
          </div>
        </div>
        </body></html>"""
        await self.page.set_content(html)
        self.assertFalse(await has_visible_ai_popup(self.page))

        await self.page.set_content(
            _SCREENSHOT_POPUP_HTML
            + '<div class="yidun_popup"><div class="yidun_modal" style="position:fixed;left:10px;top:10px;width:300px;height:200px;">验证</div></div>'
        )
        self.assertFalse(await has_visible_ai_popup(self.page))
        self.assertFalse(await dismiss_ai_assistant_popup(self.page))

    async def test_fallback_detects_custom_vue_modal_without_el_dialog(self):
        html = """<!doctype html><html><head><meta charset="utf-8"><style>
        .custom-card { position: fixed; left: 100px; top: 80px; width: 500px; padding: 20px; background: #fff; }
        </style></head><body>
        <div id="custom-modal" class="custom-card">
          <div>AI助教小智给你出题啦！</div>
          <div>弹题是为了帮助同学们巩固知识点，不会影响到大家作业和考试的成绩。</div>
          <div>【单选题】测试题</div>
          <div>A. 正确</div>
          <button onclick="document.getElementById('custom-modal').style.display='none'">关闭</button>
        </div>
        </body></html>"""
        await self.page.set_content(html)
        self.assertTrue(await has_visible_ai_popup(self.page))
        self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))

    async def test_js_click_fallback_and_header_icon_fallback_and_skips_virtual_human(self):
        html = """<!doctype html><html><head><meta charset="utf-8"><style>
        .el-dialog__wrapper { position: fixed; inset: 0; }
        .el-dialog { width: 500px; padding: 20px; background: #fff; }
        </style></head><body>
        <video id="vh" class="virtual-human-video home-human"></video>
        <video id="course"></video>
        <div id="playTopic-dialog" class="el-dialog__wrapper">
          <div class="el-dialog">
            <button class="el-dialog__headerbtn" onclick="document.getElementById('playTopic-dialog').style.display='none';">×</button>
            <div>AI助教小智给你出题啦！</div>
            <div>弹题是为了帮助同学们巩固知识点，不会影响到大家作业和考试的成绩。</div>
            <div class="topic-title">【单选题】测试</div>
          </div>
        </div>
        <script>
          const vh = document.getElementById('vh');
          const course = document.getElementById('course');
          vh.play = () => { window.__vhPlayed = true; return Promise.resolve(); };
          course.play = () => { window.__coursePlayed = true; return Promise.resolve(); };
          Object.defineProperty(vh, 'paused', { get: () => true });
          Object.defineProperty(course, 'paused', { get: () => true });
          Object.defineProperty(course, 'ended', { get: () => false });
        </script>
        </body></html>"""
        await self.page.set_content(html)
        orig_locator = self.page.locator

        class _FailingClickLocator:
            def __init__(self, inner):
                self._inner = inner

            @property
            def first(self):
                return _FailingClickLocator(self._inner.first)

            async def count(self):
                return await self._inner.count()

            async def click(self, timeout=None):
                raise RuntimeError("simulated pointer intercept")

        with patch.object(self.page, "locator", side_effect=lambda s: _FailingClickLocator(orig_locator(s))):
            self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))
        flags = await self.page.evaluate(
            "() => ({ vh: !!window.__vhPlayed, course: !!window.__coursePlayed })"
        )
        self.assertFalse(flags["vh"])
        self.assertTrue(flags["course"])


class _StopPolling(BaseException):
    pass


class AiPopupTaskIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_has_blocking_overlay_includes_ai_popup(self):
        with (
            patch.object(tasks, "has_visible_verification", AsyncMock(return_value=False)),
            patch.object(tasks, "has_visible_element", AsyncMock(return_value=False)),
            patch.object(tasks, "has_visible_ai_popup", AsyncMock(return_value=True)),
        ):
            self.assertTrue(await tasks.has_blocking_overlay(object()))

    async def test_skip_questions_handles_ai_popup_on_studywisdomh5_and_studyvideoh5(self):
        for url in (
            "https://studywisdomh5.zhihuishu.com/course/1",
            "https://studyvideoh5.zhihuishu.com/stuStudy?recruitAndCourseId=1",
        ):
            with self.subTest(url=url):
                event_loop = asyncio.Event()

                class _FakePage:
                    def __init__(self, target_url):
                        self.url = target_url
                        self.wait_for_load_state = AsyncMock()
                        self.wait_for_selector = AsyncMock(
                            side_effect=AssertionError("不应回退到 .el-scrollbar__view 等待")
                        )

                page = _FakePage(url)
                dismiss = AsyncMock(side_effect=[True, _StopPolling()])
                with (
                    patch.object(tasks, "dismiss_ai_assistant_popup", dismiss),
                    patch.object(tasks, "has_visible_element", AsyncMock(return_value=False)),
                    patch.object(tasks.asyncio, "sleep", AsyncMock()),
                ):
                    with self.assertRaises(_StopPolling):
                        await tasks.skip_questions(page, event_loop)
                self.assertTrue(event_loop.is_set())
                self.assertEqual(dismiss.await_count, 2)


if __name__ == "__main__":
    unittest.main()
