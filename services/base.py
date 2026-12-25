"""Lớp cơ sở cho mọi service: kiểm quyền, ghi audit_log."""
import json

from models import User, make_user
from repositories import Database, Repositories, now

from .validators import AppError, PermissionDenied


class BaseService:
    def __init__(self, db: Database):
        self.db = db
        self.repo = Repositories(db)

    def require(self, actor: User, permission: str = "business") -> User:
        """Đọc lại tài khoản từ CSDL: tài khoản đã bị xóa mất quyền ngay lập tức."""
        row = self.repo.users.get(actor.id) if actor else None
        if not row or not row["active"] or row["username"] != actor.username:
            raise PermissionDenied("Phiên đăng nhập không còn hiệu lực. Vui lòng đăng nhập lại.")
        user = make_user(row)
        if not user.can(permission):
            raise PermissionDenied("Chỉ Quản trị viên được thực hiện thao tác này.")
        return user

    def audit(self, actor: User, action: str, entity: str, entity_id=None, old=None, new=None) -> None:
        dump = lambda v: None if v is None else json.dumps(v, ensure_ascii=False, default=str)
        hide = lambda v: {k: x for k, x in v.items() if k not in
                          ("password_hash", "salt", "data", "search_text")} if isinstance(v, dict) else v
        self.repo.audit_log.insert(
            user_id=actor.id, username=actor.username, at=now(), action=action, entity=entity,
            entity_id=None if entity_id is None else str(entity_id),
            old_value=dump(hide(old)), new_value=dump(hide(new)))

    def found(self, repo, row_id, label: str) -> dict:
        row = repo.get(row_id) if row_id is not None else None
        if not row:
            raise AppError(f"Không tìm thấy {label}.")
        return row
