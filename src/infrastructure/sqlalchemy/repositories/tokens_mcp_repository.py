"""src/infrastructure/sqlalchemy/repositories/tokens_mcp_repository.py."""

from sqlalchemy.orm import Session

from src.domain.auth.entities import TokenAccesoPersonal
from src.domain.auth.ports import RepositorioTokensMcpPort
from src.infrastructure.sqlalchemy.models_tokens_mcp import TokenAccesoPersonalModel


class MySQLTokensMcpRepository(RepositorioTokensMcpPort):
    """Implementación SQLAlchemy / MySQL del repositorio de tokens PAT para MCP."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _to_entity(self, model: TokenAccesoPersonalModel) -> TokenAccesoPersonal:
        return TokenAccesoPersonal(
            id=model.id,
            usuario_id=model.usuario_id,
            nombre=model.nombre,
            prefijo=model.prefijo,
            token_hash=model.token_hash,
            scope=model.scope,
            ultimo_uso_en=model.ultimo_uso_en,
            expira_en=model.expira_en,
            revocado_en=model.revocado_en,
            creado_en=model.creado_en,
        )

    def guardar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        model = TokenAccesoPersonalModel(
            id=token.id,
            usuario_id=token.usuario_id,
            nombre=token.nombre,
            prefijo=token.prefijo,
            token_hash=token.token_hash,
            scope=token.scope,
            ultimo_uso_en=token.ultimo_uso_en,
            expira_en=token.expira_en,
            revocado_en=token.revocado_en,
            creado_en=token.creado_en,
        )
        self.db.add(model)
        self.db.commit()
        self.db.refresh(model)
        return self._to_entity(model)

    def obtener_por_id(self, token_id: str) -> TokenAccesoPersonal | None:
        model = self.db.query(TokenAccesoPersonalModel).filter(TokenAccesoPersonalModel.id == token_id).first()
        return self._to_entity(model) if model else None

    def buscar_por_prefijo_y_hash(self, prefijo: str, token_hash: str) -> TokenAccesoPersonal | None:
        model = (
            self.db.query(TokenAccesoPersonalModel)
            .filter(
                TokenAccesoPersonalModel.prefijo == prefijo,
                TokenAccesoPersonalModel.token_hash == token_hash,
            )
            .first()
        )
        return self._to_entity(model) if model else None

    def listar_por_usuario(self, usuario_id: str) -> list[TokenAccesoPersonal]:
        models = (
            self.db.query(TokenAccesoPersonalModel)
            .filter(
                TokenAccesoPersonalModel.usuario_id == usuario_id,
                TokenAccesoPersonalModel.revocado_en.is_(None),
            )
            .order_by(TokenAccesoPersonalModel.creado_en.desc())
            .all()
        )
        return [self._to_entity(m) for m in models]

    def actualizar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        model = self.db.query(TokenAccesoPersonalModel).filter(TokenAccesoPersonalModel.id == token.id).first()
        if model is not None:
            model.nombre = token.nombre
            model.ultimo_uso_en = token.ultimo_uso_en
            model.revocado_en = token.revocado_en
            model.expira_en = token.expira_en
            model.scope = token.scope
            self.db.commit()
            self.db.refresh(model)
            return self._to_entity(model)
        return token
