"""tests/fakes/oauth.py — Doble en memoria compartido para OAuthRepositoryPort (#388)."""

from datetime import datetime, timezone
from typing import Any

from src.domain.oauth.entities import OAuthClient, OAuthCode, OAuthRefreshToken
from src.domain.oauth.ports import OAuthRepositoryPort


class InMemoryOAuthRepository(OAuthRepositoryPort):
    def __init__(self) -> None:
        self.clientes: dict[str, OAuthClient] = {
            "claude-ai": OAuthClient(
                client_id="claude-ai",
                client_name="Claude (Anthropic)",
                redirect_uris=("https://claude.ai/api/mcp/oauth_callback", "https://claude.com/oauth"),
                created_at=datetime.now(timezone.utc),
            )
        }
        self.codigos: dict[str, OAuthCode] = {}
        self.refresh_tokens: dict[str, OAuthRefreshToken] = {}

    def obtener_cliente(self, client_id: str) -> OAuthClient | None:
        return self.clientes.get(client_id)

    def guardar_codigo(self, codigo: OAuthCode) -> None:
        self.codigos[codigo.code_hash] = codigo

    def obtener_codigo(self, code_hash: str) -> OAuthCode | None:
        return self.codigos.get(code_hash)

    def consumir_codigo(self, code_hash: str) -> bool:
        c = self.codigos.get(code_hash)
        if c is None or c.used:
            return False
        self.codigos[code_hash] = OAuthCode(
            code_hash=c.code_hash,
            client_id=c.client_id,
            user_id=c.user_id,
            organization_id=c.organization_id,
            redirect_uri=c.redirect_uri,
            code_challenge=c.code_challenge,
            code_challenge_method=c.code_challenge_method,
            scope=c.scope,
            expires_at=c.expires_at,
            used=True,
            created_at=c.created_at,
        )
        return True

    def guardar_refresh_token(self, refresh_token: OAuthRefreshToken) -> None:
        self.refresh_tokens[refresh_token.token_hash] = refresh_token

    def obtener_refresh_token(self, token_hash: str) -> OAuthRefreshToken | None:
        return self.refresh_tokens.get(token_hash)

    def revocar_refresh_token(self, token_hash: str, ahora: datetime) -> bool:
        t = self.refresh_tokens.get(token_hash)
        if t is None or t.revoked_at is not None:
            return False
        self.refresh_tokens[token_hash] = OAuthRefreshToken(
            token_hash=t.token_hash,
            client_id=t.client_id,
            user_id=t.user_id,
            organization_id=t.organization_id,
            scope=t.scope,
            expires_at=t.expires_at,
            revoked_at=ahora,
            created_at=t.created_at,
        )
        return True

    def revocar_tokens_usuario_cliente(self, user_id: str, client_id: str, ahora: datetime) -> int:
        count = 0
        for h, t in list(self.refresh_tokens.items()):
            if t.user_id == user_id and t.client_id == client_id and t.revoked_at is None:
                self.revocar_refresh_token(h, ahora)
                count += 1
        return count

    def tiene_integracion_activa(
        self, user_id: str, client_id: str, refresh_creado_hasta: datetime | None = None
    ) -> bool:
        return any(
            t.user_id == user_id
            and t.client_id == client_id
            and t.revoked_at is None
            and (refresh_creado_hasta is None or t.created_at <= refresh_creado_hasta)
            for t in self.refresh_tokens.values()
        )

    def listar_integraciones_usuario(self, user_id: str) -> list[dict[str, Any]]:
        activas: dict[str, dict[str, Any]] = {}
        for t in self.refresh_tokens.values():
            if t.user_id == user_id and t.revoked_at is None:
                c = self.obtener_cliente(t.client_id)
                activas[t.client_id] = {
                    "client_id": t.client_id,
                    "client_name": c.client_name if c else t.client_id,
                    "scope": t.scope,
                    "created_at": t.created_at,
                }
        return list(activas.values())

    def registrar_o_actualizar_cliente(self, client_id: str, client_name: str, redirect_uris: list[str]) -> OAuthClient:
        existente = self.clientes.get(client_id)
        uris_nuevas = {u.strip() for u in redirect_uris if u.strip()}
        if existente:
            todas = sorted(set(existente.redirect_uris).union(uris_nuevas))
            cliente = OAuthClient(
                client_id=client_id,
                client_name=client_name or existente.client_name,
                redirect_uris=tuple(todas),
                created_at=existente.created_at,
            )
        else:
            cliente = OAuthClient(
                client_id=client_id,
                client_name=client_name,
                redirect_uris=tuple(sorted(uris_nuevas)),
                created_at=datetime.now(timezone.utc),
            )
        self.clientes[client_id] = cliente
        return cliente
