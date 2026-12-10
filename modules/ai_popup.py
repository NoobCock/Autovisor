# encoding=utf-8
"""智慧树「AI助教小智」课中弹题弹窗检测与自动关闭。

关键约束 (来自 studyvideoh5 前端 closeTest / topicClick 逻辑):
1. 未作答的弹题不能直接关闭, 否则会弹出阻塞提示框「未做答的弹题不能关闭」;
2. 选项与「关闭」按钮均校验 event.isTrusted 与鼠标坐标, 绝不能回退 JS el.click(),
   否则会触发 notTrustScript() 并整页重定向回智慧树首页。
"""
import asyncio
import json
import weakref

from playwright.async_api import Page
from playwright._impl._errors import TargetClosedError

from modules.logger import Logger
from modules.video_state import COURSE_VIDEO_SELECTOR

logger = Logger()

_MARK_CLOSE = "data-autovisor-ai-close"
_MARK_ICON = "data-autovisor-ai-icon"
_MARK_SUBMIT = "data-autovisor-ai-submit"
_MARK_OPT = "data-autovisor-ai-opt"
_MARK_PAGE = "data-autovisor-ai-page"
_MARK_NEXT = "data-autovisor-ai-next"
_ALL_MARKS = (_MARK_CLOSE, _MARK_ICON, _MARK_SUBMIT, _MARK_OPT, _MARK_PAGE, _MARK_NEXT)

_LOOP_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _get_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOOP_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _LOOP_LOCKS[loop] = lock
    return lock


_POPUP_SHARED_JS = r"""
const VERIFY_SELS = [
    '.yidun_popup .yidun_modal',
    '.yidun_modal__title',
    "[id^='tcaptcha_transform']",
    '#tcaptcha_iframe_dy',
    "iframe[id^='tcaptcha']",
];
const MAIN_SHELL_SEL = [
    'video', '.videoArea', '.clearfix.video',
    '.child-info.hasvideo', '.chapter-item', '.file-item', '.knowledge-content',
].join(', ');
const STRONG_AI_RE = /AI\s*助教小智给你出题|小智给你出题啦|弹题是为了帮助同学们巩固知识点/;
const SOFT_AI_RE = /AI\s*助教/;
const CONTEXT_RE = /出题|巩固知识点/;
const QUIZ_OR_CLOSE_RE = /单选题|多选题|判断题|关闭/;

const norm = (s) => (s || '').replace(/\s+/g, '');

const isVisible = (el) => {
    if (!el || !el.isConnected) return false;
    let cur = el;
    while (cur && cur !== document.documentElement) {
        const s = getComputedStyle(cur);
        if (s.display === 'none' || s.visibility === 'hidden') return false;
        const opacity = Number.parseFloat(s.opacity || '1');
        if (!Number.isNaN(opacity) && opacity <= 0.05) return false;
        cur = cur.parentElement;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
};

const isDisabled = (el) => {
    if (!el) return true;
    const blockedAncestor = el.closest && el.closest(
        "button:disabled, [aria-disabled='true'], .is-disabled, .disabled"
    );
    if (blockedAncestor) return true;
    if (el.disabled) return true;
    if ((el.getAttribute('aria-disabled') || '').toLowerCase() === 'true') return true;
    const cls = typeof el.className === 'string' ? el.className : '';
    if (/(?:^|\s|-)(?:is-disabled|disabled)(?:\s|$|-)/i.test(cls)) return true;
    const style = getComputedStyle(el);
    return style.pointerEvents === 'none' || style.cursor === 'not-allowed';
};

const isMainShell = (el) => {
    if (!el || el === document.body || el === document.documentElement || el.id === 'app') {
        return true;
    }
    if (el.matches && el.matches(MAIN_SHELL_SEL)) return true;
    return Boolean(el.querySelector && el.querySelector(MAIN_SHELL_SEL));
};

const hasVerifyVisible = () =>
    VERIFY_SELS.some(sel => [...document.querySelectorAll(sel)].some(isVisible));

const hasAiPopupText = (text) => {
    if (!text || text.length > 6000) return false;
    if (STRONG_AI_RE.test(text)) return true;
    return SOFT_AI_RE.test(text) && CONTEXT_RE.test(text) && QUIZ_OR_CLOSE_RE.test(text);
};

const findAiPopupRoot = () => {
    if (!document.body || hasVerifyVisible()) return null;
    const modalSels = [
        '#playTopic-dialog .el-dialog',
        '.el-dialog__wrapper.dialog-test .el-dialog',
        '.el-dialog__wrapper .el-dialog',
        "[role='dialog']",
        '#playTopic-dialog',
        '.el-dialog__wrapper',
    ];
    let best = null;
    let bestArea = Infinity;
    for (const sel of modalSels) {
        for (const el of document.querySelectorAll(sel)) {
            if (!isVisible(el) || isMainShell(el)) continue;
            const r = el.getBoundingClientRect();
            if (r.bottom <= 0 || r.right <= 0) continue;
            if (!hasAiPopupText(el.innerText || '')) continue;
            const area = r.width * r.height;
            if (area < bestArea) {
                best = el;
                bestArea = area;
            }
        }
        if (best) return best;
    }

    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const triggers = [];
    for (let node; (node = walk.nextNode());) {
        const val = (node.textContent || '').trim();
        if (!val || val.length > 180) continue;
        if (!STRONG_AI_RE.test(val) && !(SOFT_AI_RE.test(val) && CONTEXT_RE.test(val))) continue;
        const el = node.parentElement;
        if (el && isVisible(el)) triggers.push(el);
    }

    for (const start of triggers) {
        let cur = start.parentElement;
        for (let depth = 0; depth < 10 && cur && !isMainShell(cur); depth++, cur = cur.parentElement) {
            if (!isVisible(cur)) continue;
            const txt = cur.innerText || '';
            if (!hasAiPopupText(txt)) continue;
            const hasControl = [...cur.querySelectorAll(
                "button, [role='button'], .btn, .el-button, .el-dialog__headerbtn, .close-box, div, span"
            )].some(b => isVisible(b) && (
                norm(b.innerText) === '关闭' ||
                b.matches('.el-dialog__headerbtn, .close-box, .close-btn')
            ));
            if (!hasControl) continue;
            const r = cur.getBoundingClientRect();
            const area = r.width * r.height;
            if (area < bestArea) {
                best = cur;
                bestArea = area;
            }
        }
    }
    return best;
};
"""

_HAS_AI_POPUP_JS = f"() => {{ {_POPUP_SHARED_JS} return Boolean(findAiPopupRoot()); }}"

_CLEAR_MARKS_JS = f"""() => {{
    const attrs = {json.dumps(list(_ALL_MARKS))};
    for (const a of attrs) {{
        document.querySelectorAll('[' + a + ']').forEach(el => el.removeAttribute(a));
    }}
}}"""

_HAS_UNANSWERED_ALERT_JS = f"""() => {{
    {_POPUP_SHARED_JS}
    if (hasVerifyVisible()) return false;
    return [...document.querySelectorAll('.el-message-box__wrapper')].some(w => {{
        if (!isVisible(w)) return false;
        const t = norm(w.innerText || '');
        return t.includes('未做答') || t.includes('未作答') || t.includes('不能关闭');
    }});
}}"""

_INSPECT_AI_POPUP_JS = rf"""(visitedPages) => {{
    {_POPUP_SHARED_JS}
    const attrs = {json.dumps(list(_ALL_MARKS))};
    for (const a of attrs) {{
        document.querySelectorAll('[' + a + ']').forEach(el => el.removeAttribute(a));
    }}
    const root = findAiPopupRoot();
    if (!root) return {{ found: false }};

    const pickSmallest = (els) => {{
        let best = null, bestScore = Infinity;
        for (const el of els) {{
            const r = el.getBoundingClientRect();
            const interactive = el.matches("button, [role='button'], .btn, .el-button, a, input") ? 0 : 1e9;
            const score = interactive + r.width * r.height;
            if (score < bestScore) {{ best = el; bestScore = score; }}
        }}
        return best;
    }};

    const closeCandidates = [...root.querySelectorAll(
        "button, [role='button'], .btn, .el-button, a, input[type='button'], div, span"
    )].filter(el => {{
        if (!isVisible(el) || isDisabled(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.width > 320 || r.height > 100) return false;
        return norm(el.innerText || el.value || '') === '关闭';
    }});
    const closeEl = pickSmallest(closeCandidates);
    if (closeEl) closeEl.setAttribute({json.dumps(_MARK_CLOSE)}, '1');

    const iconEl = [...root.querySelectorAll(
        ".el-dialog__headerbtn, .el-dialog__close, .close-box, .close-btn, [aria-label='Close']"
    )].find(el => isVisible(el) && !isDisabled(el));
    if (iconEl) iconEl.setAttribute({json.dumps(_MARK_ICON)}, '1');

    const submitEl = pickSmallest([...root.querySelectorAll(
        "button, [role='button'], .btn, .el-button"
    )].filter(el => {{
        if (!isVisible(el) || isDisabled(el)) return false;
        return ['提交', '提交作答', '确定'].includes(norm(el.innerText || el.value || ''));
    }}));
    if (submitEl) submitEl.setAttribute({json.dumps(_MARK_SUBMIT)}, '1');

    const isSelectedOpt = (el) => {{
        const cls = typeof el.className === 'string' ? el.className : '';
        if (/(?:^|\s)(?:is-checked|is-selected|active|isSelect|checked|selected)(?:\s|$)/.test(cls)) {{
            return true;
        }}
        if (el.querySelector && el.querySelector('.active, .is-checked, .is-selected')) {{
            return true;
        }}
        const inp = el.querySelector("input[type='radio'], input[type='checkbox']");
        return Boolean(inp && inp.checked);
    }};

    const isCurrentAnswered = [...root.querySelectorAll(
        ".answer, .topic-title .error, .topic-title .right, " +
        ".topic-item .active, .topic-option-item.active, .item-topic.active, " +
        ".option.is-checked, .option.is-selected, .option.active, " +
        ".el-radio.is-checked, .el-checkbox.is-checked"
    )].some(el => isVisible(el)) || [...root.querySelectorAll("input[type='radio'], input[type='checkbox']")].some(i => i.checked);

    let optEl = [...root.querySelectorAll(
        ".topic-item, .option, .el-radio, .el-checkbox, [role='radio'], [role='checkbox']"
    )].find(el => isVisible(el) && !isDisabled(el) && !isSelectedOpt(el));
    if (!optEl) {{
        const textOpts = [...root.querySelectorAll("li, label, div")].filter(el => {{
            if (!isVisible(el) || isDisabled(el) || isSelectedOpt(el)) return false;
            const r = el.getBoundingClientRect();
            if (r.width < 40 || r.height < 16 || r.height > 140) return false;
            return /^\s*[A-H]\s*[.．、:：]/.test((el.innerText || '').trim());
        }});
        optEl = textOpts.find(el => !textOpts.some(other => other !== el && el.contains(other)));
    }}
    if (optEl) optEl.setAttribute({json.dumps(_MARK_OPT)}, '1');

    const visited = new Set(Array.isArray(visitedPages) ? visitedPages : []);
    const activePageEl = root.querySelector(".el-pager .number.active, .number.active");
    const activePage = activePageEl ? norm(activePageEl.innerText) : "";
    const pageEls = [...root.querySelectorAll(".el-pager .number, .number")].filter(
        el => isVisible(el) && !isDisabled(el)
    );
    const nextPageEl = pageEls.find(el => {{
        const t = norm(el.innerText);
        return t && t !== activePage && !visited.has(t);
    }});
    if (nextPageEl) nextPageEl.setAttribute({json.dumps(_MARK_PAGE)}, '1');

    const nextEl = [...root.querySelectorAll(
        "button.btn-next, .btn-next, button, [role='button'], .next"
    )].find(el => {{
        if (!isVisible(el) || isDisabled(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.width > 80 || r.height > 80) return false;
        const t = norm(el.innerText || el.getAttribute('aria-label') || '');
        return el.matches('.btn-next, .next') || t === '>' || t === '下一题';
    }});
    if (nextEl) nextEl.setAttribute({json.dumps(_MARK_NEXT)}, '1');

    return {{
        found: true,
        activePage,
        isCurrentAnswered,
        hasClose: Boolean(closeEl),
        hasIcon: Boolean(iconEl),
        hasSubmit: Boolean(submitEl),
        hasOption: Boolean(optEl),
        hasNextPage: Boolean(nextPageEl),
        hasNext: Boolean(nextEl),
    }};
}}"""


async def has_visible_ai_popup(page: Page) -> bool:
    """检测当前页面是否存在可见的「AI助教小智」课中弹题弹窗。"""
    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return False
    try:
        return (await evaluate(_HAS_AI_POPUP_JS)) is True
    except TargetClosedError:
        raise
    except Exception as exc:
        logger.debug_throttled(
            "ai_popup:visible",
            f"AI助教弹窗检测跳过: {logger.summarize_exception(exc)}",
        )
        return False


async def _trusted_click(page: Page, selector: str) -> bool:
    """只通过 Playwright 原生鼠标点击触发 isTrusted=true 事件, 不回退 JS click。"""
    locator_fn = getattr(page, "locator", None)
    if not callable(locator_fn):
        return False
    try:
        loc = locator_fn(selector).first
        if await loc.count() <= 0:
            return False
        await loc.click(timeout=1500)
        return True
    except TargetClosedError:
        raise
    except Exception as exc:
        logger.debug_throttled(
            f"ai_popup:click:{selector}",
            f"原生点击跳过({selector}): {logger.summarize_exception(exc)}",
        )
        return False


async def _dismiss_blocking_alert(page: Page) -> None:
    try:
        if (await page.evaluate(_HAS_UNANSWERED_ALERT_JS)) is True:
            if not await _trusted_click(
                page, ".el-message-box__wrapper:visible .el-message-box__headerbtn"
            ):
                await _trusted_click(
                    page, ".el-message-box__wrapper:visible .el-message-box__btns button"
                )
            await _wait_ms(page, 250)
    except TargetClosedError:
        raise
    except Exception:
        pass


async def _wait_ms(page: Page, ms: int) -> None:
    wait_fn = getattr(page, "wait_for_timeout", None)
    if callable(wait_fn):
        await wait_fn(ms)
    else:
        await asyncio.sleep(ms / 1000)


async def _resume_course_video(page: Page) -> None:
    try:
        await page.evaluate(
            f"() => {{ const v = document.querySelector({json.dumps(COURSE_VIDEO_SELECTOR)}); "
            "if (v && v.paused && !v.ended) v.play().catch(() => {}); }"
        )
    except TargetClosedError:
        logger.debug("ai_popup:resume 浏览器已关闭.")
    except Exception as exc:
        logger.debug_throttled(
            "ai_popup:resume",
            f"关闭AI助教弹窗后恢复播放跳过: {logger.summarize_exception(exc)}",
        )


async def _clear_marks(page: Page) -> None:
    try:
        if callable(getattr(page, "evaluate", None)):
            await page.evaluate(_CLEAR_MARKS_JS)
    except Exception:
        pass


async def _answer_all_questions(page: Page, max_pages: int = 15) -> bool:
    """逐页为未作答题目以原生点击选定选项, 全部就绪后返回 True。"""
    visited: list[str] = []
    for _ in range(max_pages):
        await _dismiss_blocking_alert(page)
        info = await page.evaluate(_INSPECT_AI_POPUP_JS, visited)
        if not isinstance(info, dict) or not info.get("found"):
            return True

        active_page = info.get("activePage") or ""
        if active_page and active_page not in visited:
            visited.append(active_page)

        if not info.get("isCurrentAnswered") and info.get("hasOption"):
            await _trusted_click(page, f"[{_MARK_OPT}='1']")
            await _wait_ms(page, 250)
            after = await page.evaluate(_INSPECT_AI_POPUP_JS, visited)
            if (
                isinstance(after, dict)
                and after.get("found")
                and not after.get("isCurrentAnswered")
                and after.get("hasOption")
            ):
                await _trusted_click(page, f"[{_MARK_OPT}='1']")
                await _wait_ms(page, 250)
            info = after if isinstance(after, dict) else info

        if info.get("hasSubmit"):
            await _trusted_click(page, f"[{_MARK_SUBMIT}='1']")
            await _wait_ms(page, 300)

        if info.get("hasNextPage"):
            if await _trusted_click(page, f"[{_MARK_PAGE}='1']"):
                await _wait_ms(page, 250)
                continue
        if info.get("hasNext"):
            if await _trusted_click(page, f"[{_MARK_NEXT}='1']"):
                await _wait_ms(page, 250)
                continue
        return True
    return False


async def dismiss_ai_assistant_popup(page: Page) -> bool:
    """检测并关闭「AI助教小智」课中弹题弹窗, 关闭后恢复播放并返回 True。"""
    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return False

    async with _get_lock():
        try:
            if not await has_visible_ai_popup(page):
                return False

            logger.info("检测到 AI助教小智弹题弹窗, 正在作答并关闭.")
            await _answer_all_questions(page)
            await _dismiss_blocking_alert(page)

            info = await evaluate(_INSPECT_AI_POPUP_JS, [])
            if not isinstance(info, dict) or not info.get("found"):
                logger.info("AI助教小智弹题弹窗已关闭(作答完成).")
                logger.event("AI助教弹窗", 结果="已关闭", 方式="作答完成")
                await _resume_course_video(page)
                return True

            method = None
            if info.get("hasClose") and await _trusted_click(page, f"[{_MARK_CLOSE}='1']"):
                await _wait_ms(page, 400)
                await _dismiss_blocking_alert(page)
                if not await has_visible_ai_popup(page):
                    method = "作答后关闭"

            if method is None and info.get("hasIcon"):
                if await _trusted_click(page, f"[{_MARK_ICON}='1']"):
                    await _wait_ms(page, 400)
                    await _dismiss_blocking_alert(page)
                    if not await has_visible_ai_popup(page):
                        method = "作答后关闭图标"

            if method is not None:
                logger.info(f"AI助教小智弹题弹窗已关闭({method}).")
                logger.event("AI助教弹窗", 结果="已关闭", 方式=method)
                await _resume_course_video(page)
                return True

            logger.event("AI助教弹窗", interval=30, 结果="未关闭")
            return False
        except TargetClosedError:
            logger.debug("ai_popup 浏览器已关闭.")
            return False
        except Exception as exc:
            logger.debug_throttled(
                "ai_popup:dismiss",
                f"处理AI助教弹窗跳过: {logger.summarize_exception(exc)}",
            )
            return False
        finally:
            await _clear_marks(page)
