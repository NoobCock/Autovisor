# encoding=utf-8
"""智慧树「AI助教小智」课中弹题弹窗检测与自动关闭。"""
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
_MARK_NEXT = "data-autovisor-ai-next"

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
    return r.width > 0 && r.height > 0 &&
        r.bottom > 0 && r.right > 0 &&
        r.top < window.innerHeight && r.left < window.innerWidth;
};

const isDisabled = (el) => {
    if (!el) return true;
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
            if (!hasAiPopupText(el.innerText || '')) continue;
            const r = el.getBoundingClientRect();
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
    const attrs = {json.dumps([_MARK_CLOSE, _MARK_ICON, _MARK_SUBMIT, _MARK_OPT, _MARK_NEXT])};
    for (const a of attrs) {{
        document.querySelectorAll('[' + a + ']').forEach(el => el.removeAttribute(a));
    }}
}}"""

_INSPECT_AI_POPUP_JS = rf"""() => {{
    {_POPUP_SHARED_JS}
    const attrs = {json.dumps([_MARK_CLOSE, _MARK_ICON, _MARK_SUBMIT, _MARK_OPT, _MARK_NEXT])};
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
        const inp = el.querySelector("input[type='radio'], input[type='checkbox']");
        return Boolean(inp && inp.checked);
    }};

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

    const nextEl = [...root.querySelectorAll(
        "button, [role='button'], .el-icon-arrow-right, .btn-next, .next, i, span"
    )].find(el => {{
        if (!isVisible(el) || isDisabled(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.width > 80 || r.height > 80) return false;
        const t = norm(el.innerText || el.getAttribute('aria-label') || '');
        return el.matches('.el-icon-arrow-right, .btn-next') || t === '>' || t === '下一题';
    }});
    if (nextEl) nextEl.setAttribute({json.dumps(_MARK_NEXT)}, '1');

    return {{
        found: true,
        hasClose: Boolean(closeEl),
        hasIcon: Boolean(iconEl),
        hasSubmit: Boolean(submitEl),
        hasOption: Boolean(optEl),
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


async def _click_marked(page: Page, attr: str) -> bool:
    sel = f"[{attr}='1']"
    locator_fn = getattr(page, "locator", None)
    if callable(locator_fn):
        try:
            loc = locator_fn(sel).first
            if await loc.count() > 0:
                try:
                    await loc.click(timeout=1500)
                    return True
                except TargetClosedError:
                    raise
                except Exception:
                    pass
        except TargetClosedError:
            raise
        except Exception:
            pass
    try:
        return bool(
            await page.evaluate(
                f"() => {{ const el = document.querySelector({json.dumps(sel)}); "
                "if (!el) return false; el.click(); return true; }"
            )
        )
    except TargetClosedError:
        raise
    except Exception:
        return False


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


async def _try_escape(page: Page) -> None:
    press_fn = getattr(page, "press", None)
    if callable(press_fn):
        try:
            await press_fn(".el-dialog", "Escape", timeout=1000)
            return
        except TargetClosedError:
            raise
        except Exception:
            pass
    keyboard = getattr(page, "keyboard", None)
    if keyboard is not None and callable(getattr(keyboard, "press", None)):
        try:
            await keyboard.press("Escape")
        except TargetClosedError:
            raise
        except Exception:
            pass


async def _clear_marks(page: Page) -> None:
    try:
        if callable(getattr(page, "evaluate", None)):
            await page.evaluate(_CLEAR_MARKS_JS)
    except Exception:
        pass


async def dismiss_ai_assistant_popup(page: Page) -> bool:
    """检测并关闭「AI助教小智」课中弹题弹窗, 关闭后恢复播放并返回 True。"""
    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return False

    async with _get_lock():
        try:
            info = await evaluate(_INSPECT_AI_POPUP_JS)
            if not isinstance(info, dict) or not info.get("found"):
                return False

            logger.info("检测到 AI助教小智弹题弹窗, 正在尝试自动关闭.")
            method = None

            # 1. 优先直接点击底部「关闭」按钮 (该弹题不影响作业和考试成绩)
            if info.get("hasClose") and await _click_marked(page, _MARK_CLOSE):
                await _wait_ms(page, 350)
                if not await has_visible_ai_popup(page):
                    method = "关闭按钮"

            # 2. 若需作答后才能关闭, 选一个选项(最多翻 5 页)/提交后重试「关闭」
            if method is None:
                for _ in range(5):
                    cur = await evaluate(_INSPECT_AI_POPUP_JS)
                    if not isinstance(cur, dict) or not cur.get("found"):
                        method = "答题后关闭"
                        break
                    acted = False
                    if cur.get("hasOption"):
                        acted = await _click_marked(page, _MARK_OPT)
                        await _wait_ms(page, 200)
                    if cur.get("hasSubmit"):
                        acted = await _click_marked(page, _MARK_SUBMIT) or acted
                        await _wait_ms(page, 300)
                    if cur.get("hasClose") and await _click_marked(page, _MARK_CLOSE):
                        await _wait_ms(page, 350)
                        if not await has_visible_ai_popup(page):
                            method = "答题后关闭"
                            break
                    if cur.get("hasNext") and await _click_marked(page, _MARK_NEXT):
                        await _wait_ms(page, 250)
                        continue
                    if not acted:
                        break

            # 3. 兜底: 尝试右上角关闭图标与 Escape
            if method is None:
                cur = await evaluate(_INSPECT_AI_POPUP_JS)
                if isinstance(cur, dict) and cur.get("found") and cur.get("hasIcon"):
                    await _click_marked(page, _MARK_ICON)
                    await _wait_ms(page, 350)
                if await has_visible_ai_popup(page):
                    await _try_escape(page)
                    await _wait_ms(page, 350)
                if not await has_visible_ai_popup(page):
                    method = "关闭图标/Escape"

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
