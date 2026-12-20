"""Local WorkBuddy model choices, filtered like the 5.12.5 task scheduler."""
import json
import re

from .errors import BridgeError

EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")
TASK_DEFAULTS = dict(model_id="deepseek-v4.1-flash", thinking=True,
                     reasoning_effort="max", context_window=1_000_000)


def _capabilities(model):
    reasoning = model.get("reasoning") or {}
    only = bool(model.get("onlyReasoning"))
    supports = only or bool(model.get("supportsReasoning") or reasoning.get("supportedEfforts"))
    efforts = [v for v in reasoning.get("supportedEfforts", []) if v in EFFORTS]
    window = model.get("contextWindow") or {}
    maximum = model.get("maxInputTokens")
    sizes = sorted({n for n in window.get("supportedLengths", [])
                    if type(n) is int and n > 0 and (maximum is None or n <= maximum)})
    # WorkBuddy accepts an override only when the model has multiple valid presets.
    windows = sizes if len(sizes) >= 2 else []
    default = window.get("defaultLength")
    return dict(model_id=model["id"], name=model.get("name", model["id"]),
                supports_thinking=supports,
                can_disable_thinking=supports and not only and reasoning.get("canDisableThinking") is not False,
                reasoning_efforts=efforts, default_effort=reasoning.get("defaultEffort"),
                context_windows=windows,
                default_window=default if default in windows else (windows[0] if windows else maximum))


def catalog(profile):
    directory = profile / "product-snapshots"
    file = max(directory.glob("acc-product-config*.json"), key=lambda f: f.stat().st_mtime_ns, default=None)
    if file is None:
        raise BridgeError("MODEL_CATALOG_UNAVAILABLE",
                          "未找到 WorkBuddy 本地模型清单，请启动并登录客户端后重试")
    try:
        config = json.loads(file.read_text(encoding="utf-8-sig"))
        agents = [a for a in config["agents"] if {"cli", "default"}.issubset(a.get("tags", []))]
    except (OSError, ValueError, KeyError, TypeError):
        raise BridgeError("MODEL_CATALOG_UNAVAILABLE",
                          "WorkBuddy 本地模型清单无法解析，请重新启动客户端后重试") from None
    if len(agents) != 1 or not agents[0].get("models"):
        raise BridgeError("MODEL_CATALOG_AMBIGUOUS", "无法确定 WorkBuddy 默认任务代理的模型清单")
    allowed = set(agents[0]["models"])
    models = {m["id"]: _capabilities(m) for m in config["models"]
              if m.get("id") in allowed and not m.get("disabled") and m.get("supportsToolCall") is not False}
    if not models:
        raise BridgeError("MODEL_CATALOG_EMPTY", "本机任务模型清单为空")
    return models


def parse_window(value):
    if value is None or type(value) is int:
        return value
    if isinstance(value, str):
        match = re.fullmatch(r"([0-9]{1,9})([km]?)", value.strip().lower())
        if match:
            return int(match[1]) * {"": 1, "k": 1000, "m": 1000000}[match[2]]
    raise BridgeError("INVALID_MODEL", "context_window 使用整数 token 数或十进制 K/M 档位，例如 1M")


def resolve(profile, model_id=None, thinking=None, reasoning_effort=None, context_window=None):
    if model_id is None:
        model_id = TASK_DEFAULTS["model_id"]
    models = catalog(profile)
    key = re.sub(r"\s+", "-", model_id.strip().lower())
    if key not in models:
        raise BridgeError("INVALID_MODEL", "未知或不可用于定时任务的模型，请先用 wb_models 查询 model_id")
    model = models[key]
    # Fail if the preferred model loses a preset. A different model inherits only
    # compatible defaults. Explicit overrides are always validated as supplied.
    preferred = key == TASK_DEFAULTS["model_id"]
    if thinking is None and (preferred or model["supports_thinking"]):
        thinking = TASK_DEFAULTS["thinking"]
    if reasoning_effort is None and thinking and (
            preferred or TASK_DEFAULTS["reasoning_effort"] in model["reasoning_efforts"]):
        reasoning_effort = TASK_DEFAULTS["reasoning_effort"]
    if context_window is None and (preferred or TASK_DEFAULTS["context_window"] in model["context_windows"]):
        context_window = TASK_DEFAULTS["context_window"]
    return validate(model, thinking, reasoning_effort, context_window)


def validate(model, thinking, reasoning_effort, context_window):
    key = model["model_id"]
    if thinking is not None and type(thinking) is not bool:
        raise BridgeError("INVALID_MODEL", "thinking 必须为布尔值")
    if thinking is not None and not model["supports_thinking"]:
        raise BridgeError("INVALID_MODEL", f"{key} 未声明可设置思考模式")
    if thinking is False and reasoning_effort is not None:
        raise BridgeError("INVALID_MODEL", "关闭思考时不能指定推理强度")
    if thinking is False and not model["can_disable_thinking"]:
        raise BridgeError("INVALID_MODEL", f"{key} 的定时任务不能关闭思考")
    if reasoning_effort is not None:
        reasoning_effort = reasoning_effort.strip().lower()
        if reasoning_effort not in model["reasoning_efforts"]:
            raise BridgeError("INVALID_MODEL", f"{key} 可用推理强度为 {model['reasoning_efforts']}")
    window = parse_window(context_window)
    if window is not None and window not in model["context_windows"]:
        raise BridgeError("INVALID_MODEL", f"{key} 可选上下文窗口为 {model['context_windows']}，不支持 {window}")
    if thinking is None:
        thinking = model["supports_thinking"]
    return (key, int(thinking), reasoning_effort, window)


def check_stored(profile, row):
    if row["model_id"] is None:
        if row["model_is_thinking"] or row["reasoning_effort"] or row["context_window"] is not None:
            raise BridgeError("INVALID_MODEL", "未指定模型的任务中存在模型参数")
        return
    model = catalog(profile).get(row["model_id"])
    if model is None:
        raise BridgeError("INVALID_MODEL", "模型已不在当前定时任务清单中，请重新配置")
    # Non-reasoning models store zero even though they have no thinking control.
    flag: bool | None = bool(row["model_is_thinking"])
    if not flag and not model["supports_thinking"]:
        flag = None
    validate(model, flag, row["reasoning_effort"], row["context_window"])
