import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

from playwright.async_api import async_playwright

from modules import tasks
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


def _build_stustudy_popup_html(*, num_questions: int = 1, pre_alert: bool = False) -> str:
    """构造与 studyvideoh5 前端 stuStudy.js 一致的 #playTopic-dialog 测试页面。"""
    return f"""<!doctype html>
<html>
<head><meta charset="utf-8"><style>
body {{ margin: 0; font-family: sans-serif; }}
.video-wrap {{ width: 800px; height: 450px; }}
.el-dialog__wrapper {{ position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 2000; }}
.el-dialog {{ width: 640px; margin: 40px auto; background: #fff; padding: 20px; position: relative; }}
.el-dialog__headerbtn {{ position: absolute; right: 16px; top: 16px; cursor: pointer; }}
.el-pager {{ display: flex; list-style: none; gap: 8px; padding: 0; }}
.el-pager .number {{ padding: 4px 10px; border-radius: 50%; cursor: pointer; }}
.el-pager .number.active {{ background: #409eff; color: #fff; }}
.topic-item {{ padding: 8px; cursor: pointer; list-style: none; }}
.topic-option-item.active, .item-topic.active {{ color: #409eff; font-weight: bold; }}
.btn {{ display: inline-block; padding: 6px 24px; border: 1px solid #ccc; border-radius: 16px; cursor: pointer; }}
.el-message-box__wrapper {{ position: fixed; inset: 0; background: rgba(0,0,0,.4); z-index: 3000; display: none; }}
.el-message-box {{ width: 360px; margin: 120px auto; background: #fff; padding: 16px; position: relative; }}
.el-message-box__headerbtn {{ position: absolute; right: 12px; top: 12px; cursor: pointer; }}
</style></head>
<body>
  <div class="video-wrap">
    <video id="v" width="640" height="360"></video>
    <div class="videoArea"></div>
    <div class="chapter-item">1.1 AI助教小智</div>
  </div>
  <div id="playTopic-dialog" class="el-dialog__wrapper dialog-test">
    <div class="el-dialog" role="dialog" aria-label="弹题测验">
      <button class="el-dialog__headerbtn" id="hdr-close">×</button>
      <h4>AI助教小智给你出题啦！学习过程中有问题，随时<a href="https://example.com" onclick="window.__linkClicked = true; return false;">点我</a></h4>
      <p>弹题是为了帮助同学们巩固知识点，不会影响到大家作业和考试的成绩。</p>
      <div class="topic">
        <div class="el-pagination">
          <button type="button" class="btn-prev" disabled="disabled">&lt;</button>
          <ul class="el-pager" id="pager"></ul>
          <button type="button" class="btn-next" id="btn-next">&gt;</button>
        </div>
        <div class="radio">
          <p class="topic-title" id="q-title"></p>
          <ul class="topic-list" id="q-list"></ul>
          <div id="q-answer" style="display:none"><p class="answer">正确答案：<span>A</span></p></div>
        </div>
      </div>
      <span class="dialog-footer">
        <div class="btn" id="close-btn">关闭</div>
      </span>
    </div>
  </div>
  <div class="el-message-box__wrapper" id="alert-box">
    <div class="el-message-box">
      <button type="button" class="el-message-box__headerbtn" id="alert-close">×</button>
      <div class="el-message-box__message"><p>未做答的弹题不能关闭</p></div>
    </div>
  </div>
  <script>
    const v = document.getElementById('v');
    v.play = () => {{ window.__videoPlayCalled = true; return Promise.resolve(); }};
    Object.defineProperty(v, 'paused', {{ get: () => !window.__videoPlayCalled }});
    Object.defineProperty(v, 'ended', {{ get: () => false }});

    const total = {num_questions};
    let cur = 0;
    const questions = Array.from({{ length: total }}, (_, i) => ({{
      type: i === 1 ? '多选题' : '单选题',
      isCheckbox: i === 1,
      title: `第${{i + 1}}题`,
      isCheck: false,
      selected: new Set(),
      options: ['A. 选项一', 'B. 选项二', 'C. 选项三'],
    }}));

    function render() {{
      const pager = document.getElementById('pager');
      pager.innerHTML = '';
      for (let i = 0; i < total; i++) {{
        const li = document.createElement('li');
        li.className = 'number' + (i === cur ? ' active' : '');
        li.textContent = String(i + 1);
        li.onclick = () => {{ cur = i; render(); }};
        pager.appendChild(li);
      }}
      const nextBtn = document.getElementById('btn-next');
      if (cur >= total - 1) nextBtn.setAttribute('disabled', 'disabled');
      else nextBtn.removeAttribute('disabled');

      const q = questions[cur];
      document.getElementById('q-title').textContent = `【${{q.type}}】${{q.title}}`;
      const list = document.getElementById('q-list');
      list.innerHTML = '';
      q.options.forEach((optText, idx) => {{
        const li = document.createElement('li');
        li.className = 'topic-item';
        const isSel = q.selected.has(idx);
        const cls = isSel ? ' active' : '';
        li.innerHTML = `<span class="topic-option-item${{cls}}">${{optText.slice(0,2)}}</span><div class="item-topic${{cls}}">${{optText.slice(2)}}</div>`;
        li.onclick = (e) => {{
          if ('isTrusted' in e) {{
            if (!e.isTrusted || !e.clientX || !e.clientY) return;
          }}
          if (q.isCheckbox) {{
            if (q.selected.has(idx)) q.selected.delete(idx);
            else q.selected.add(idx);
          }} else {{
            q.selected = new Set([idx]);
          }}
          q.isCheck = q.selected.size > 0;
          render();
        }};
        list.appendChild(li);
      }});
      document.getElementById('q-answer').style.display = q.isCheck ? 'block' : 'none';
    }}

    function closeTest(e) {{
      if (e && e.isTrusted === false) {{
        window.__notTrustScriptTriggered = true;
        return;
      }}
      const done = questions.filter(q => q.isCheck).length;
      if (done !== questions.length) {{
        window.__unansweredAlertCount = (window.__unansweredAlertCount || 0) + 1;
        document.getElementById('alert-box').style.display = 'block';
        return;
      }}
      document.getElementById('playTopic-dialog').style.display = 'none';
      window.__closeSucceeded = true;
    }}

    document.getElementById('close-btn').addEventListener('click', closeTest);
    document.getElementById('hdr-close').addEventListener('click', () => closeTest({{}}));
    document.getElementById('alert-close').addEventListener('click', () => {{
      document.getElementById('alert-box').style.display = 'none';
    }});
    if ({str(pre_alert).lower()}) {{
      document.getElementById('alert-box').style.display = 'block';
    }}
    render();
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

    async def test_single_question_answers_then_trusted_closes_without_alert_or_redirect(self):
        await self.page.set_content(_build_stustudy_popup_html(num_questions=1))
        self.assertTrue(await has_visible_ai_popup(self.page))
        self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))
        flags = await self.page.evaluate(
            "() => ({ closed: !!window.__closeSucceeded, link: !!window.__linkClicked, "
            "notTrust: !!window.__notTrustScriptTriggered, "
            "alertCount: window.__unansweredAlertCount || 0, play: !!window.__videoPlayCalled })"
        )
        self.assertTrue(flags["closed"])
        self.assertFalse(flags["link"])
        self.assertFalse(flags["notTrust"])
        self.assertEqual(flags["alertCount"], 0)
        self.assertTrue(flags["play"])

    async def test_multi_question_with_checkbox_answers_all_pages_before_close(self):
        await self.page.set_content(_build_stustudy_popup_html(num_questions=3))
        self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))
        flags = await self.page.evaluate(
            "() => ({ closed: !!window.__closeSucceeded, "
            "notTrust: !!window.__notTrustScriptTriggered, "
            "alertCount: window.__unansweredAlertCount || 0 })"
        )
        self.assertTrue(flags["closed"])
        self.assertFalse(flags["notTrust"])
        self.assertEqual(flags["alertCount"], 0)

    async def test_clears_preexisting_unanswered_alert_then_completes_safely(self):
        await self.page.set_content(_build_stustudy_popup_html(num_questions=2, pre_alert=True))
        self.assertTrue(await dismiss_ai_assistant_popup(self.page))
        self.assertFalse(await has_visible_ai_popup(self.page))
        flags = await self.page.evaluate(
            "() => ({ closed: !!window.__closeSucceeded, notTrust: !!window.__notTrustScriptTriggered })"
        )
        self.assertTrue(flags["closed"])
        self.assertFalse(flags["notTrust"])

    async def test_never_falls_back_to_untrusted_js_click_when_click_is_blocked(self):
        await self.page.set_content(_build_stustudy_popup_html(num_questions=1))
        orig_locator = self.page.locator

        class _BlockedLocator:
            def __init__(self, inner):
                self._inner = inner

            @property
            def first(self):
                return _BlockedLocator(self._inner.first)

            async def count(self):
                return await self._inner.count()

            async def click(self, timeout=None):
                raise RuntimeError("blocked by overlay")

        with patch.object(self.page, "locator", side_effect=lambda s: _BlockedLocator(orig_locator(s))):
            self.assertFalse(await dismiss_ai_assistant_popup(self.page))
        flags = await self.page.evaluate(
            "() => ({ notTrust: !!window.__notTrustScriptTriggered })"
        )
        self.assertFalse(flags["notTrust"])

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
            _build_stustudy_popup_html(num_questions=1)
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

    async def test_skip_questions_does_not_escape_when_ai_popup_remains_visible(self):
        event_loop = asyncio.Event()

        class _FakePage:
            url = "https://studyvideoh5.zhihuishu.com/stuStudy?recruitAndCourseId=1"
            wait_for_load_state = AsyncMock()
            wait_for_selector = AsyncMock(
                side_effect=AssertionError("AI弹题仍在显示时不应回退到旧版 Escape 处理")
            )
            press = AsyncMock(side_effect=AssertionError("不应向 #playTopic-dialog 发送 Escape"))

        with (
            patch.object(tasks, "dismiss_ai_assistant_popup", AsyncMock(return_value=False)),
            patch.object(tasks, "has_visible_ai_popup", AsyncMock(side_effect=[True, _StopPolling()])),
            patch.object(tasks.asyncio, "sleep", AsyncMock()),
        ):
            with self.assertRaises(_StopPolling):
                await tasks.skip_questions(_FakePage(), event_loop)
        self.assertFalse(event_loop.is_set())


if __name__ == "__main__":
    unittest.main()
