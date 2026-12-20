"""Audit event contracts. No free text enters details or summary templates."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Any, Self
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import insert
from sqlmodel import Session

from app.models import AuditLog, ProductStatus, User, get_datetime_utc

logger = logging.getLogger(__name__)
UNAVAILABLE = "审计服务暂不可用，请稍后重试"


class AuditError(Exception):
    """The caller must abort its transaction and never return a partial result."""


def client_ip(request: Request) -> str | None:
    # ASGI server resolves trusted proxies. Never parse caller-supplied headers.
    peer = request.client
    if not peer or "%" in peer.host:
        return None
    try:
        return str(ip_address(peer.host))
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class AuditContext:
    source: str
    actor_id: UUID | None = None
    actor_email: str | None = None
    actor_role: str | None = None
    ip_address: str | None = None

    @classmethod
    def for_user(cls, user: User, request: Request) -> Self:
        return cls("user", user.id, user.email, user.role.value, client_ip(request))


WORKER = AuditContext("worker")
SYSTEM = AuditContext("system")


def context_for(session: Session) -> AuditContext:
    # A request session is initialized by get_db, even before authentication.
    context: AuditContext = session.info.get("audit_context", WORKER)
    return context


type Rule = Callable[[Any], bool]


def one_of(*choices: str) -> Rule:
    return lambda v: isinstance(v, str) and v in choices


def between(lo: int = 0, hi: int = 2**31 - 1) -> Rule:
    return lambda v: type(v) is int and lo <= v <= hi


def fields(*names: str) -> Rule:
    def valid(value: Any) -> bool:
        return (
            type(value) is list
            and 0 < len(value) <= len(names)
            and all(type(k) is str and k in names for k in value)
            and len(set(value)) == len(value)
        )

    return valid


def boolean(value: Any) -> bool:
    return type(value) is bool


def identifier(value: Any) -> bool:
    return isinstance(value, UUID)


@dataclass(frozen=True)
class Event:
    summary: str
    required: Mapping[str, Rule] = field(default_factory=dict)
    optional: Mapping[str, Rule] = field(default_factory=dict)


role = one_of("admin", "operator")
product_status = one_of(*ProductStatus)
product_created = {"version": between(1), "to_status": product_status}
product_change = {**product_created, "from_status": product_status}
decision = {**product_change, "review_id": identifier}
selection = {"task_id": identifier, "trigger": one_of("manual", "scheduled")}
target = {"product_id": identifier, "enabled": boolean}
comparison = {"product_id": identifier, "target_count": between(1)}
listing = {"product_id": identifier, "attempt_no": between(1)}
terminal = one_of("succeeded", "failed")
rpa = {
    "provider": one_of("mock", "yingdao"),
    "scenario": one_of("listing_form", "report_export"),
    "attempt_no": between(1, 11),
}
stock = {
    "inventory_log_id": identifier,
    "quantity_before": between(),
    "delta": between(-(2**31 - 1)),
    "quantity_after": between(),
}
order_stock = {**stock, "order_id": identifier}
order = {
    "order_source": one_of("manual", "external_sync"),
    "total_quantity": between(1, 2**63 - 1),
    "version": between(1),
}
document = {
    "kind": one_of("policy", "faq"),
    "version": between(1, 2**63 - 1),
    "chunk_count": between(),
}

ACTIONS = {
    "auth.login_success": Event("登录成功"),
    "auth.login_failure": Event("登录失败", {"reason_code": one_of("LOGIN_REJECTED")}),
    "auth.access_denied": Event(
        "拒绝访问",
        {
            "reason_code": one_of(
                "MISSING_AUTH", "INVALID_AUTH", "INACTIVE", "FORBIDDEN"
            )
        },
        {"operation": one_of("audit_list", "audit_export")},
    ),
    "auth.recovery_request": Event("收到找回密码申请"),
    "auth.reset_failure": Event(
        "密码重置失败", {"reason_code": one_of("RESET_REJECTED")}
    ),
    "auth.rpa_denied": Event(
        "影刀身份验证失败", {"reason_code": one_of("RPA_AUTH_REJECTED")}
    ),
    "user.create": Event("创建账号"),
    "user.update": Event(
        "更新账号资料", {"changed_fields": fields("email", "full_name")}
    ),
    "user.role_change": Event("变更账号角色", {"from_role": role, "to_role": role}),
    "user.active_change": Event(
        "变更账号启用状态", {"from_active": boolean, "to_active": boolean}
    ),
    "user.password_change": Event("修改密码"),
    "user.password_reset": Event("重置密码"),
    "user.delete": Event("删除账号"),
    "user.recovery_preview": Event("预览密码重置邮件"),
    "item.create": Event("创建个人条目"),
    "item.update": Event("修改个人条目"),
    "item.delete": Event("删除个人条目"),
    "product_image.generate": Event("生成商品主图"),
    "selection_task.create": Event("创建选品任务", {"enabled": boolean}),
    "selection_task.update": Event("修改选品任务", {"enabled": boolean}),
    "selection_run.enqueue": Event("选品任务入队", selection),
    "selection_run.finish": Event(
        "选品任务结束",
        {
            **selection,
            "to_status": terminal,
            "fetched_count": between(),
            "inserted_count": between(),
            "duplicate_count": between(),
            "invalid_count": between(),
        },
    ),
    "comparison_target.create": Event("绑定竞品", target),
    "comparison_target.update": Event("修改竞品配置", target),
    "comparison_run.enqueue": Event("比价任务入队", comparison),
    "comparison_run.finish": Event(
        "比价任务结束",
        {
            **comparison,
            "to_status": one_of("succeeded", "partial", "failed"),
            "quoted_count": between(),
            "failed_count": between(),
        },
    ),
    "product.create": Event("创建商品", product_created),
    "product.import": Event(
        "导入候选商品", {**product_created, "candidate_id": identifier}
    ),
    "product.update": Event(
        "更新商品资料",
        {
            **product_change,
            "changed_fields": fields(
                "name",
                "category",
                "image_url",
                "cost_price",
                "sale_price",
                "source_platform",
            ),
        },
    ),
    "product.delete": Event("删除商品"),
    "product.submit_review": Event("提交商品复审", product_change),
    "product.approve": Event("通过商品审核", decision),
    "product.reject": Event("驳回商品审核", decision),
    "product.list": Event("上架商品", product_change, {"listing_task_id": identifier}),
    "product.delist": Event("下架商品", product_change),
    "listing_task.enqueue": Event("自动上架任务入队", listing),
    "listing_task.retry": Event("重试自动上架", listing),
    "listing_task.finish": Event(
        "自动上架任务结束",
        {**listing, "to_status": terminal, "outcome_unknown": boolean},
        {
            "error_code": one_of(
                "PLATFORM_REJECTED",
                "ADAPTER_UNAVAILABLE",
                "PRODUCT_CHANGED",
                "PLATFORM_TIMEOUT",
                "WORKER_TIMEOUT",
                "RESULT_UNKNOWN",
            )
        },
    ),
    "rpa_token.create": Event("创建影刀凭据"),
    "rpa_token.rotate": Event("轮换影刀凭据", {"previous_id": identifier}),
    "rpa_token.revoke": Event("撤销影刀凭据"),
    "rpa_task.enqueue": Event("影刀任务入队", {**rpa, "to_status": one_of("queued")}),
    "rpa_task.dispatch": Event(
        "派发影刀任务",
        {**rpa, "from_status": one_of("queued"), "to_status": one_of("dispatched")},
    ),
    "rpa_task.start": Event(
        "开始影刀任务",
        {**rpa, "from_status": one_of("dispatched"), "to_status": one_of("running")},
    ),
    "rpa_task.finish": Event(
        "影刀任务结束",
        {
            **rpa,
            "from_status": one_of("queued", "dispatched", "running"),
            "to_status": terminal,
        },
        {
            "error_code": one_of(
                "RPA_EXECUTION_FAILED",
                "RPA_FORM_VALIDATION_FAILED",
                "RPA_PLATFORM_UNAVAILABLE",
                "RPA_CONFIG_MISSING",
                "RPA_LEASE_TIMEOUT",
                "RPA_WRITEBACK_FAILED",
            )
        },
    ),
    "rpa_task.retry": Event(
        "重试影刀任务",
        {**rpa, "from_status": one_of("failed"), "to_status": one_of("queued")},
    ),
    "inventory.inbound": Event("商品入库", stock),
    "inventory.adjust": Event("盘点调整库存", stock),
    "inventory.threshold_change": Event(
        "调整低库存阈值", {"from_threshold": between(), "to_threshold": between()}
    ),
    "inventory.order_debit": Event("下单扣减库存", order_stock),
    "inventory.order_return": Event("取消订单退回库存", order_stock),
    "inventory_alert.acknowledge": Event("确认库存告警"),
    "order.create": Event("创建订单", {**order, "to_status": one_of("pending")}),
    "order.status_change": Event(
        "推进订单状态",
        {
            **order,
            "from_status": one_of("pending", "paid", "shipped"),
            "to_status": one_of("paid", "shipped", "completed"),
        },
    ),
    "order.cancel": Event(
        "取消订单，退回 {total_quantity} 件",
        {
            **order,
            "from_status": one_of("pending", "paid"),
            "to_status": one_of("canceled"),
        },
    ),
    "kb_document.upload": Event("上传知识文档", document),
    "kb_document.update": Event("更新知识文档", document),
    "kb_document.delete": Event("删除知识文档", document),
    "support_session.create": Event("创建客服会话"),
    "support_session.ask": Event(
        "完成客服问答",
        {"turn_no": between(1, 2**63 - 1), "outcome": one_of("answered", "handoff")},
    ),
    "audit_log.export": Event("导出审计日志", {"row_count": between(0, 2**63 - 1)}),
}


def _validate_source(action: str, source: str) -> None:
    if source == "system":
        permitted = action == "user.create"
    elif source == "anonymous":
        permitted = action in {
            "auth.login_failure",
            "auth.reset_failure",
            "auth.recovery_request",
            "auth.access_denied",
            "auth.rpa_denied",
            "user.create",
            "user.password_reset",
        }
    elif source == "rpa_client":
        permitted = action in {"rpa_task.dispatch", "rpa_task.start", "rpa_task.finish"}
    elif source == "worker":
        permitted = action.partition(".")[0] in {
            "selection_task",
            "selection_run",
            "comparison_target",
            "comparison_run",
            "product",
            "listing_task",
            "rpa_task",
            "inventory",
            "inventory_alert",
            "order",
        }
    elif source == "user":
        permitted = action not in {
            "auth.login_failure",
            "auth.reset_failure",
            "auth.recovery_request",
            "auth.rpa_denied",
            "user.password_reset",
            "selection_run.finish",
            "comparison_run.finish",
            "listing_task.finish",
            "rpa_task.dispatch",
            "rpa_task.start",
            "rpa_task.finish",
        }
    else:
        permitted = False
    if not permitted:
        raise AuditError


def _validate(
    action: str, source: str, facts: Mapping[str, Any], *, stored: bool
) -> dict[str, Any]:
    event = ACTIONS.get(action)
    _validate_source(action, source)
    if not event:
        raise AuditError
    if not event.required.keys() <= facts.keys():
        raise AuditError
    detail: dict[str, Any] = {"source": source}
    for key, value in facts.items():
        rule = event.required.get(key) or event.optional.get(key)
        if stored and rule is identifier and isinstance(value, str):
            try:
                value = UUID(value)
            except ValueError:
                raise AuditError from None
        if not rule or not rule(value):
            raise AuditError
        detail[key] = str(value) if isinstance(value, UUID) else value
    if "delta" in detail and (
        not detail["delta"]
        or detail["quantity_before"] + detail["delta"] != detail["quantity_after"]
    ):
        raise AuditError
    return detail


def safe_detail(action: str, detail: dict[str, Any]) -> dict[str, Any]:
    """Revalidate even restored rows before exposing JSON or exporting CSV."""
    facts = detail.copy()
    return _validate(action, facts.pop("source", ""), facts, stored=True)


def append_audit(
    session: Session,
    context: AuditContext,
    action: str,
    resource_id: UUID | None,
    facts: Mapping[str, Any],
) -> None:
    """Append on the caller's connection. No commit, rollback or RETURNING."""
    try:
        detail = _validate(action, context.source, facts, stored=False)
        if resource_id is not None and not identifier(resource_id):
            raise AuditError
        statement = (
            insert(AuditLog)
            .inline()
            .values(
                id=uuid4(),
                created_at=get_datetime_utc(),
                actor_id=context.actor_id,
                actor_email=context.actor_email,
                actor_role=context.actor_role,
                ip_address=context.ip_address,
                action=action,
                resource_type=action.partition(".")[0],
                resource_id=resource_id,
                summary=ACTIONS[action].summary.format_map(detail),
                detail_json=detail,
            )
        )
        session.connection().execute(statement)
    except Exception:
        logger.error("Audit append failed. Check migrations and database availability.")
        raise AuditError from None
