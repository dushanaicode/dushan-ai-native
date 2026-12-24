import asyncio
import json
import re
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, aclosing
from importlib.resources import files
from time import monotonic

from anyio import CancelScope
from pydantic import ValidationError

from framework.common.dates.date_utils import DateUtils
from framework.common.exception.exceptions.base_business_exception import BaseBusinessException
from framework.common.utils.asyncio_utils import AsyncioUtils
from framework.starter_ai.core.ai_handler_registrar import AiHandlerRegistrar
from framework.starter_ai.core.tool.tool_feedback import ToolFeedback
from framework.starter_ai.core.tool.tool_registry import ToolRegistry
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.model.ai_event import AiEvent, EventData, EventName
from framework.starter_ai.model.decision import Decision
from framework.starter_ai.model.delta import Delta
from framework.starter_ai.model.done import Done
from framework.starter_ai.model.error import Error
from framework.starter_ai.model.finish_chunk import FinishChunk
from framework.starter_ai.model.limits import Limits
from framework.starter_ai.model.model_message import ModelMessage
from framework.starter_ai.model.model_request import ModelRequest
from framework.starter_ai.model.model_target import ModelTarget
from framework.starter_ai.model.module_count import ModuleCount
from framework.starter_ai.model.read_record import ReadRecord
from framework.starter_ai.model.receipt import Receipt
from framework.starter_ai.model.search import Search
from framework.starter_ai.model.start import Start
from framework.starter_ai.model.step import Step
from framework.starter_ai.model.text_chunk import TextChunk
from framework.starter_ai.model.tool_call import ToolCall
from framework.starter_ai.model.tool_delta_chunk import ToolDeltaChunk
from framework.starter_ai.model.tool_end import ToolEnd
from framework.starter_ai.model.tool_start import ToolStart
from framework.starter_ai.model.turn import Turn
from framework.starter_ai.model.usage import CallState, Usage
from framework.starter_ai.model.usage_chunk import UsageChunk
from framework.starter_ai.model.usage_event import UsageEvent
from framework.starter_ai.provider.base_provider import BaseProvider, provider_for
from framework.starter_ai.spi.ai_approval_provider import AiApprovalProvider
from framework.starter_ai.spi.ai_model_source import AiModelSource
from framework.starter_ai.spi.ai_tool_source import AiToolSource
from framework.starter_ai.spi.ai_usage_hook import AiUsageHook
from framework.starter_i18n.public import I18nTranslator


class ToolCallingEngine:
    """每次提问独享上下文、工具映射和预算。确认是单独请求，不续跑模型。"""

    # 限定为竖线分隔的控制标签，并要求独立的调用词。不按供应商或工具名匹配。
    _control_tag = re.compile(
        r"</?([|｜]{1,2})[A-Za-z0-9_.-]{1,64}\1(?:[ \t]{1,8}[A-Za-z0-9_.-]{1,48})?>"
    )
    _call_word = re.compile(r"(?<![a-z0-9])calls?(?![a-z0-9])", re.IGNORECASE)

    @classmethod
    def _visible_text(cls, text: str) -> tuple[str, str]:
        if "<" not in text:
            return text, ""
        for tag in cls._control_tag.finditer(text):
            if cls._call_word.search(tag.group()):
                raise AiException(AiErrorCodes.INVALID_STREAM)
        # 最长标签为 127 字符。只暂存可能跨增量的标签前缀，其余文字即时发送。
        start = text.rfind("<", -127)
        if start >= 0:
            tail = text[start:]
            if ">" not in tail and (
                tail in ("<", "</") or tail.startswith(("<|", "<｜", "</|", "</｜"))
            ):
                return text[:start], tail
        return text, ""

    def __init__(
        self,
        handlers: AiHandlerRegistrar,
        models: AiModelSource,
        tools: AiToolSource,
        approvals: AiApprovalProvider,
        usage: AiUsageHook,
        date_utils: DateUtils,
        translator: I18nTranslator,
    ) -> None:
        self._handlers = handlers
        self._models = models
        self._tools = tools
        self._approvals = approvals
        self._usage = usage
        self._dates = date_utils
        self._translator = translator
        resources = files("framework.starter_ai").joinpath("resources")
        self._prompt = resources.joinpath("system.txt").read_text(encoding="utf-8").strip()
        self._instructions = resources.joinpath("tools.txt").read_text(encoding="utf-8").strip()
        self._summary = resources.joinpath("summary.txt").read_text(encoding="utf-8").strip()
        if not self._prompt or not self._instructions or not self._summary:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)

    async def resume(self, decision: Decision) -> Receipt:
        claim = await self._approvals.claim(decision)
        if isinstance(claim, Receipt):
            return claim
        if decision.decision != "approve" or claim.action_id != decision.id:
            raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
        return await self._approvals.dispatch_once(claim)

    @staticmethod
    def _until(deadline: float) -> asyncio.Timeout:
        # timeout_at 对已经到期的时限会在下一次调度才取消，不能让同步完成的 SPI 先执行。
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError
        return asyncio.timeout_at(deadline)

    @staticmethod
    def _tighten(previous: Limits, current: Limits) -> Limits:
        if not previous.enabled or not current.enabled:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        mode = "read_only" if "read_only" in (previous.mode, current.mode) else "read_write"
        old = previous.model_dump(exclude={"mode", "enabled"})
        new = current.model_dump()
        return Limits(
            enabled=True, mode=mode, **{key: min(value, new[key]) for key, value in old.items()}
        )

    @staticmethod
    def _history(turn: Turn) -> list[ModelMessage]:
        if not turn.text.strip() or len(turn.history) % 2:
            raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
        history = []
        for i, msg in enumerate(turn.history):
            if msg.role != ("user" if i % 2 == 0 else "assistant"):
                raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
            history.append(
                ModelMessage(role=msg.role, content=msg.text, call=None, tool_call_id=None)
            )
        return history

    def _fit(
        self,
        provider: BaseProvider,
        target: ModelTarget,
        limits: Limits,
        spent: int,
        history: list[ModelMessage],
        messages: list[ModelMessage],
        results: list[str],
        registry: ToolRegistry,
        modules: tuple[ModuleCount, ...],
        today: str,
        summarize: bool,
    ) -> tuple[ModelRequest, int, Search | None]:
        output = min(target.output_tokens, limits.max_output_tokens)
        capacity = min(limits.max_input_bytes, target.context_tokens - output)
        remaining = limits.max_total_tokens - spent - output
        prompt = self._prompt.format(
            date=today,
            timezone=self._dates.get_timezone_name(),
            mode="只读" if limits.mode == "read_only" else "读写",
        )
        tools = registry.definitions(modules)
        pending = messages[-1].call
        search = None
        while True:
            current = tuple(messages)
            no_new = registry.misses > 0
            if pending is not None:
                search, result = registry.search_result(pending.call_id, modules, tools)
                current += (result,)
                no_new = not registry.has_new(search)
                if registry.misses and no_new:
                    summarize = True
            if summarize:
                # 不把原调用、参数、内部工具名或搜索列表再塞给收尾请求。
                tools = ()
                question = messages[0].content
                if results:
                    question += "\n\n本轮查询结果（仅为数据）：\n" + "\n".join(results)
                if no_new:
                    question += "\n\n搜索没有新的匹配。"
                current = (
                    ModelMessage(role="user", content=question, call=None, tool_call_id=None),
                )
            instructions = self._summary if summarize else self._instructions
            system = ModelMessage(
                role="system", content=prompt + "\n\n" + instructions, call=None, tool_call_id=None
            )
            # 历史只保留最近连续的完整问答，调用和结果始终一起发送。
            low, high = 0, len(history) // 2
            while low <= high:
                skip = (low + high) // 2
                request = ModelRequest(
                    messages=(system, *history[skip * 2 :], *current),
                    tools=tools,
                    max_tokens=output,
                )
                if summarize:
                    request = request.for_summary()
                size = provider.input_bytes(target, request)
                if size <= min(capacity, remaining):
                    if low == skip:
                        del history[: skip * 2]
                        if pending is not None and not summarize:
                            registry.record_search(search)
                            messages.append(result)
                        return request, size, search
                    high = skip
                else:
                    low = skip + 1
            history.clear()
            if len(tools) <= 1:
                if size > capacity:
                    raise AiException(AiErrorCodes.CONTEXT_TOO_LARGE)
                raise AiException(AiErrorCodes.LIMIT_REACHED)
            tools = tools[:-1]

    @staticmethod
    def _meter(
        state: CallState,
        started: float,
        error: int | None,
        tokens: UsageChunk | None,
        input_bytes: int,
        output_bytes: int,
    ) -> Usage:
        if tokens is not None:
            meter, count_in, count_out = "actual", tokens.input_tokens, tokens.output_tokens
        elif state == "completed" or output_bytes:
            meter, count_in, count_out = (
                "estimated",
                (input_bytes + 2) // 3,
                (output_bytes + 2) // 3,
            )
        else:
            meter, count_in, count_out = "unknown", None, None
        return Usage(
            state=state,
            meter=meter,
            input_tokens=count_in,
            output_tokens=count_out,
            elapsed_ms=int((monotonic() - started) * 1000),
            error_code=error,
        )

    async def _settle(self, turn: Turn, index: int, usage: Usage) -> None:
        async with asyncio.timeout(3):
            await self._usage.finished(turn, index, usage)

    async def _exchange(
        self,
        turn: Turn,
        step: Step,
        provider: BaseProvider,
        target: ModelTarget,
        request: ModelRequest,
        deadline: float,
        spent: int,
    ) -> AsyncGenerator[Delta | Usage | tuple[str, str, str], None]:
        """一条远端请求只记一笔。暂停给下游发送时不在消费方任务上挂定时器。"""
        async with self._until(deadline):
            await self._handlers.chain.run_before_model(step)
        async with self._until(deadline):
            await self._usage.started(turn, step.index)
        started = monotonic()
        output_bytes = 0
        pending_text = ""
        tokens = None
        finish = None
        parts: list[ToolDeltaChunk] = []
        call = None
        state: CallState = "unknown"
        error = None
        try:
            source = provider.stream(target, request)
            try:
                while True:
                    async with self._until(deadline):
                        item = await anext(source, None)
                    if item is None:
                        break
                    if finish is not None:
                        raise AiException(AiErrorCodes.INVALID_STREAM)
                    if isinstance(item, TextChunk):
                        output_bytes += len(item.text.encode())
                        visible, pending_text = self._visible_text(pending_text + item.text)
                        if visible:
                            yield Delta(text=visible)
                    elif isinstance(item, ToolDeltaChunk):
                        parts.append(item)
                        output_bytes += sum(
                            len(v.encode())
                            for v in (item.name, item.call_id, item.arguments_delta)
                            if v is not None
                        )
                    elif isinstance(item, UsageChunk):
                        if tokens is not None:
                            raise AiException(AiErrorCodes.INVALID_STREAM)
                        tokens = item
                        total = tokens.input_tokens + tokens.output_tokens
                        if (
                            total > target.context_tokens
                            or total + spent > step.limits.max_total_tokens
                            or tokens.output_tokens > request.max_tokens
                        ):
                            raise AiException(AiErrorCodes.LIMIT_REACHED)
                    elif isinstance(item, FinishChunk):
                        finish = item
            finally:
                if isinstance(source, AsyncGenerator):
                    with CancelScope(shield=True):
                        async with asyncio.timeout(3):
                            await source.aclose()
            if finish is None or (finish.reason == "tool_calls") != bool(parts) or not output_bytes:
                raise AiException(AiErrorCodes.INVALID_STREAM)
            if pending_text:
                if self._control_tag.fullmatch(pending_text + ">") and self._call_word.search(
                    pending_text
                ):
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                yield Delta(text=pending_text)
            if parts:
                if request.tool_choice == "none":
                    raise AiException(AiErrorCodes.LIMIT_REACHED)
                call = provider.assemble_tool_call(parts)
            state = "completed"
        except (asyncio.CancelledError, GeneratorExit):
            state = "cancelled"
            raise
        except TimeoutError:
            state, error = "failed", AiErrorCodes.TIMEOUT.code
        except BaseBusinessException as exc:
            state, error = "failed", exc.error_code.code
        finally:
            usage = self._meter(state, started, error, tokens, step.input_bytes, output_bytes)
            await AsyncioUtils.run_cancellation_shielded(self._settle(turn, step.index, usage))
        yield usage
        if call is not None:
            yield call

    @staticmethod
    def _query_error(call: ToolCall) -> str | None:
        if "query" not in call.arguments:
            return "缺少搜索字段 query（required）。"
        if len(call.arguments) != 1:
            return "搜索只允许 query 字段（extra_forbidden）。"
        query = call.arguments["query"]
        if not isinstance(query, str):
            return "query 必须是字符串（string_type）。"
        if not 1 <= len(query.strip()) <= 64:
            return "query 去除首尾空白后须有 1 至 64 个字符（length）。"
        return None

    async def stream(self, turn: Turn) -> AsyncGenerator[AiEvent, None]:
        seq = 0

        def event(kind: EventName, data: EventData) -> AiEvent:
            nonlocal seq
            seq += 1
            return AiEvent(v=1, seq=seq, type=kind, request_id=turn.request_id, data=data)

        loop = asyncio.get_running_loop()
        start = loop.time()
        limits = turn.limits
        registry = ToolRegistry(limits)
        ids: set[str] = set()
        queries: set[str] = set()
        commands: set[tuple[str, str]] = set()
        spent = 0
        modules: tuple[ModuleCount, ...] = ()
        yield event(
            "start", Start(conversation_id=turn.conversation_id, message_id=turn.message_id)
        )
        try:
            today = self._dates.now().date().isoformat()
            history = self._history(turn)
            text = turn.text
            employee_text = "\n".join([m.text for m in turn.history if m.role == "user"] + [text])
            words = re.findall(r"[\w-]{2,}", employee_text)
            if (
                not re.search(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]", employee_text)
                and sum(word.isalpha() for word in words) >= 2
            ):
                # 不让中文资料改变回答语言，只提示模型，不改员工原话和历史。
                text += (
                    "\n\n(Reply in the language of this message, not in Chinese. "
                    "Keep names as they are.)"
                )
            messages = [ModelMessage(role="user", content=text, call=None, tool_call_id=None)]
            results: list[str] = []
            reads: list[ReadRecord] = []
            for index in range(1, turn.limits.max_steps + 1):
                async with self._until(start + limits.turn_seconds):
                    limits = self._tighten(limits, await self._models.load_limits())
                deadline = start + limits.turn_seconds
                if index > limits.max_steps or spent >= limits.max_total_tokens:
                    raise AiException(AiErrorCodes.LIMIT_REACHED)

                current = turn.model_copy(update={"limits": limits})
                raw_call = None
                stack = AsyncExitStack()
                try:
                    async with self._until(deadline):
                        if index == 1:
                            modules = await self._tools.module_counts()
                        target = await stack.enter_async_context(self._models.open_model(current))
                    provider = provider_for(target.protocol, self._handlers.providers)
                    registry.restrict(limits)
                    summarize = (
                        index == limits.max_steps
                        or len(ids) >= limits.max_tool_calls
                        or registry.misses >= 2
                    )
                    request, size, search = self._fit(
                        provider,
                        target,
                        limits,
                        spent,
                        history,
                        messages,
                        results,
                        registry,
                        modules,
                        today,
                        summarize,
                    )
                    if search is not None:
                        yield event("search", search)
                    step = Step(
                        index=index,
                        tool_count=len(request.tools),
                        input_bytes=size,
                        limits=limits,
                    )
                    async with aclosing(
                        self._exchange(current, step, provider, target, request, deadline, spent)
                    ) as exchange:
                        async for output in exchange:
                            if isinstance(output, Delta):
                                yield event("delta", output)
                            elif isinstance(output, Usage):
                                usage = output
                            else:
                                raw_call = output
                finally:
                    with CancelScope(shield=True):
                        async with asyncio.timeout(3):
                            await stack.aclose()
                del target
                yield event(
                    "usage",
                    UsageEvent(
                        step=index,
                        meter=usage.meter,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                    ),
                )
                if usage.error_code is not None:
                    yield event("error", Error(code=usage.error_code, state="failed"))
                    return
                if usage.meter == "actual":
                    spent += usage.input_tokens + usage.output_tokens
                else:
                    spent += size + request.max_tokens
                if raw_call is None:
                    yield event("done", Done(state="completed"))
                    return

                call_id, name, arguments = raw_call
                if call_id in ids:
                    raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
                # 先扣调用次数，纠错和成功调用共用预算。
                ids.add(call_id)
                async with self._until(deadline):
                    limits = self._tighten(limits, await self._models.load_limits())
                if (
                    len(ids) > limits.max_tool_calls
                    or index >= limits.max_steps
                    or spent >= limits.max_total_tokens
                ):
                    raise AiException(AiErrorCodes.LIMIT_REACHED)
                tool_deadline = min(start + limits.turn_seconds, loop.time() + limits.tool_seconds)
                feedback = ToolFeedback(call_id, name, self._translator)
                if name not in {tool.name for tool in request.tools[: 2 * limits.tool_limit + 1]}:
                    messages.extend(
                        feedback.invalid("工具不在当前列表，请使用现有工具或重新搜索。")
                    )
                    continue
                try:
                    call = ToolCall(
                        call_id=call_id, name=name, arguments=provider.decode_object(arguments)
                    )
                except (ValueError, RecursionError):
                    messages.extend(
                        feedback.invalid(
                            "arguments 必须是键唯一且数值有限的 JSON 对象（json_object）。"
                        )
                    )
                    continue
                assistant = ModelMessage(
                    role="assistant", content=None, call=call, tool_call_id=None
                )
                if name == "search_tools":
                    reason = self._query_error(call)
                    if reason is not None:
                        messages.extend(feedback.invalid(reason))
                        continue
                    query = call.arguments["query"].strip()
                    if query.casefold() in queries:
                        registry.misses += 1
                        messages.extend(
                            feedback.invalid("已搜索过相同关键词，没有新的匹配，请使用当前工具。")
                        )
                        continue
                    queries.add(query.casefold())
                    try:
                        async with self._until(tool_deadline):
                            result = await self._tools.search(query, limits)
                    except BaseBusinessException as exc:
                        messages.extend(feedback.business(exc))
                        continue
                    modules = result.modules
                    registry.restrict(limits)
                    registry.replace(result)
                    messages.append(assistant)
                    continue

                spec = registry.resolve(name)
                if spec.effect == "write" and limits.mode != "read_write":
                    messages.extend(feedback.invalid("当前是只读模式，无法修改数据。"))
                    continue
                try:
                    async with self._until(tool_deadline):
                        prepared = await self._tools.prepare(spec, call)
                except ValidationError as exc:
                    messages.extend(feedback.validation(exc))
                    continue
                except BaseBusinessException as exc:
                    messages.extend(feedback.business(exc))
                    continue
                if (
                    prepared.spec != spec
                    or prepared.normalized.route_key != spec.route_key
                    or prepared.normalized.definition_hash != spec.definition_hash
                ):
                    raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
                key = (spec.route_key, prepared.argument_hash)
                if key in commands:
                    messages.extend(
                        feedback.invalid("已请求过相同操作，请调整参数或使用已有结果。")
                    )
                    continue
                commands.add(key)
                if spec.effect == "write":
                    try:
                        async with self._until(tool_deadline):
                            proposal = await self._approvals.save(
                                turn.model_copy(update={"limits": limits}), prepared, tuple(reads)
                            )
                    except BaseBusinessException as exc:
                        if exc.error_code not in (
                            AiErrorCodes.NO_CHANGES,
                            AiErrorCodes.UNVERIFIED_VALUE,
                            AiErrorCodes.UNREAD_CLEAR,
                            AiErrorCodes.UNREAD_LIST,
                            AiErrorCodes.UNREAD_TARGET,
                        ):
                            raise
                        commands.discard(key)
                        messages.extend(feedback.proposal_rejected(exc))
                        continue
                    yield event("waiting", proposal)
                    return

                yield event("tool_start", ToolStart(call_id=call.call_id, route_key=spec.route_key))
                try:
                    async with self._until(tool_deadline):
                        read = await self._tools.execute_read(prepared)
                except BaseBusinessException as exc:
                    messages.extend(feedback.business(exc))
                    continue
                content = read.model_dump_json()
                if len(content.encode()) > limits.result_bytes:
                    messages.extend(feedback.too_large())
                    continue
                registry.misses = 0
                # 只转述已投影且在预算内的业务数据，不重放请求参数或传输标识。
                note = "，结果已截断" if read.truncated else ""
                if read.omitted:
                    note += "，omitted=" + ",".join(read.omitted)
                data = json.dumps(
                    read.data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                )
                cmd = prepared.normalized
                parameters = tuple(
                    name
                    for part in (cmd.path, cmd.query, cmd.body)
                    if part is not None
                    for name in part
                )
                reads.append(
                    ReadRecord(
                        route_key=spec.route_key,
                        parameters=parameters,
                        data=read.data,
                        omitted=read.omitted,
                    )
                )
                results.append(f"{spec.summary}（返回 {read.returned} 条{note}）：{data}")
                messages.extend(
                    (
                        assistant,
                        ModelMessage(role="tool", content=content, call=None, tool_call_id=call_id),
                    )
                )
                yield event("tool_end", ToolEnd(call_id=call.call_id, truncated=read.truncated))
        except TimeoutError:
            yield event("error", Error(code=AiErrorCodes.TIMEOUT.code, state="failed"))
        except BaseBusinessException as exc:
            yield event("error", Error(code=exc.error_code.code, state="failed"))
