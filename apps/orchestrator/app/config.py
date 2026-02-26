from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    database_url: str = Field(alias='DATABASE_URL')
    redis_url: str = Field(alias='REDIS_URL')
    source_root: str = Field('/udemy-courses', alias='SOURCE_ROOT')

    llm_provider: str = Field('deepseek', alias='LLM_PROVIDER')
    llm_api_base: str = Field('', alias='LLM_API_BASE')
    llm_api_key: str = Field('', alias='LLM_API_KEY')
    llm_model_writer: str = Field('', alias='LLM_MODEL_WRITER')
    llm_model_reviewer: str = Field('', alias='LLM_MODEL_REVIEWER')
    llm_model_struct: str = Field('', alias='LLM_MODEL_STRUCT')
    llm_model_parser: str = Field('', alias='LLM_MODEL_PARSER')
    llm_model_formatter: str = Field('', alias='LLM_MODEL_FORMATTER')
    enable_style_controller: bool = Field(False, alias='ENABLE_STYLE_CONTROLLER')
    llm_writer_temp: float = Field(0.7, alias='LLM_WRITER_TEMP')
    llm_reviewer_temp: float = Field(0.2, alias='LLM_REVIEWER_TEMP')
    llm_struct_temp: float = Field(0.2, alias='LLM_STRUCT_TEMP')
    llm_parser_temp: float = Field(0.3, alias='LLM_PARSER_TEMP')
    llm_formatter_temp: float = Field(0.0, alias='LLM_FORMATTER_TEMP')
    llm_timeout_seconds: float = Field(90.0, alias='LLM_TIMEOUT_SECONDS')
    llm_max_attempts: int = Field(4, alias='LLM_MAX_ATTEMPTS')
    llm_retry_base_seconds: float = Field(1.0, alias='LLM_RETRY_BASE_SECONDS')
    llm_retry_max_seconds: float = Field(12.0, alias='LLM_RETRY_MAX_SECONDS')
    llm_semaphore_wait_seconds: float = Field(30.0, alias='LLM_SEMAPHORE_WAIT_SECONDS')
    llm_slot_ttl_seconds: int = Field(120, alias='LLM_SLOT_TTL_SECONDS')
    llm_circuit_breaker_threshold: int = Field(5, alias='LLM_CIRCUIT_BREAKER_THRESHOLD')
    llm_circuit_breaker_cooldown_seconds: int = Field(60, alias='LLM_CIRCUIT_BREAKER_COOLDOWN_SECONDS')
    llm_concurrency_writer: int = Field(3, alias='LLM_CONCURRENCY_WRITER')
    llm_concurrency_reviewer: int = Field(2, alias='LLM_CONCURRENCY_REVIEWER')
    llm_concurrency_struct: int = Field(2, alias='LLM_CONCURRENCY_STRUCT')
    llm_concurrency_parser: int = Field(3, alias='LLM_CONCURRENCY_PARSER')
    llm_concurrency_formatter: int = Field(4, alias='LLM_CONCURRENCY_FORMATTER')
    llm_adaptive_enabled: bool = Field(True, alias='LLM_ADAPTIVE_ENABLED')
    llm_adaptive_min_ratio: float = Field(0.5, alias='LLM_ADAPTIVE_MIN_RATIO')
    llm_adaptive_max_ratio: float = Field(2.0, alias='LLM_ADAPTIVE_MAX_RATIO')
    llm_adaptive_increase_step: float = Field(0.25, alias='LLM_ADAPTIVE_INCREASE_STEP')
    llm_adaptive_decrease_factor: float = Field(0.6, alias='LLM_ADAPTIVE_DECREASE_FACTOR')
    llm_adaptive_cooldown_seconds: int = Field(15, alias='LLM_ADAPTIVE_COOLDOWN_SECONDS')
    llm_adaptive_state_ttl_seconds: int = Field(1800, alias='LLM_ADAPTIVE_STATE_TTL_SECONDS')

    token_budget_per_job: int = Field(120000, alias='TOKEN_BUDGET_PER_JOB')
    max_retries: int = Field(2, alias='MAX_RETRIES')
    cache_ttl_seconds: int = Field(86400, alias='CACHE_TTL_SECONDS')

    auth_jwt_secret: str = Field('replace_me_auth_secret', alias='AUTH_JWT_SECRET')
    auth_jwt_algorithm: str = Field('HS256', alias='AUTH_JWT_ALGORITHM')
    auth_access_ttl_seconds: int = Field(8 * 60 * 60, alias='AUTH_ACCESS_TTL_SECONDS')
    auth_refresh_ttl_seconds: int = Field(7 * 24 * 60 * 60, alias='AUTH_REFRESH_TTL_SECONDS')
    auth_cookie_secure: bool = Field(False, alias='AUTH_COOKIE_SECURE')
    auth_cookie_domain: str | None = Field(None, alias='AUTH_COOKIE_DOMAIN')
    auth_default_tenant_slug: str = Field('default-public', alias='AUTH_DEFAULT_TENANT_SLUG')
    auth_default_tenant_name: str = Field('Default Public Tenant', alias='AUTH_DEFAULT_TENANT_NAME')
    auth_initial_owner_email: str | None = Field(None, alias='INIT_OWNER_EMAIL')
    auth_initial_owner_password: str | None = Field(None, alias='INIT_OWNER_PASSWORD')

    billing_currency: str = Field('USD', alias='BILLING_CURRENCY')
    stripe_api_key: str = Field('', alias='STRIPE_API_KEY')
    stripe_webhook_secret: str = Field('', alias='STRIPE_WEBHOOK_SECRET')
    stripe_checkout_success_url: str = Field('http://localhost:3000/settings?billing=success', alias='STRIPE_CHECKOUT_SUCCESS_URL')
    stripe_checkout_cancel_url: str = Field('http://localhost:3000/settings?billing=cancel', alias='STRIPE_CHECKOUT_CANCEL_URL')

    alipay_app_id: str = Field('', alias='ALIPAY_APP_ID')
    alipay_gateway: str = Field('https://openapi.alipay.com/gateway.do', alias='ALIPAY_GATEWAY')
    alipay_public_key: str = Field('', alias='ALIPAY_PUBLIC_KEY')
    alipay_private_key: str = Field('', alias='ALIPAY_PRIVATE_KEY')
    alipay_notify_url: str = Field('http://localhost:8080/api/billing/webhooks/alipay', alias='ALIPAY_NOTIFY_URL')

    wechat_mch_id: str = Field('', alias='WECHAT_MCH_ID')
    wechat_api_v3_key: str = Field('', alias='WECHAT_API_V3_KEY')
    wechat_notify_url: str = Field('http://localhost:8080/api/billing/webhooks/wechat', alias='WECHAT_NOTIFY_URL')

    def active_llm_provider(self) -> str:
        provider = (self.llm_provider or 'deepseek').strip().lower()
        return provider if provider in {'deepseek', 'gemini'} else 'deepseek'

    def effective_llm_api_base(self) -> str:
        return (self.llm_api_base or '').strip()

    def effective_llm_api_key(self) -> str:
        return (self.llm_api_key or '').strip()

    def llm_model_for_role(self, role: str) -> str:
        role_name = (role or '').strip().lower()
        role_models = {
            'writer': self.llm_model_writer,
            'reviewer': self.llm_model_reviewer,
            'struct': self.llm_model_struct,
            'parser': self.llm_model_parser,
            'formatter': self.llm_model_formatter
        }
        explicit_model = (role_models.get(role_name) or '').strip()
        if not explicit_model:
            raise ValueError(f'LLM model for role "{role_name}" is required')
        return explicit_model

    def llm_temperature_for_role(self, role: str) -> float:
        role_name = (role or '').strip().lower()
        role_temps = {
            'writer': self.llm_writer_temp,
            'reviewer': self.llm_reviewer_temp,
            'struct': self.llm_struct_temp,
            'parser': self.llm_parser_temp,
            'formatter': self.llm_formatter_temp
        }
        return float(role_temps.get(role_name, self.llm_writer_temp))

    def llm_concurrency_for_role(self, role: str) -> int:
        role_name = (role or '').strip().lower()
        role_limits = {
            'writer': self.llm_concurrency_writer,
            'reviewer': self.llm_concurrency_reviewer,
            'struct': self.llm_concurrency_struct,
            'parser': self.llm_concurrency_parser,
            'formatter': self.llm_concurrency_formatter
        }
        return max(1, int(role_limits.get(role_name, self.llm_concurrency_writer)))

    def active_model_profile(self) -> str:
        provider = self.active_llm_provider()
        return (
            f'{provider}:'
            f'writer={self.llm_model_for_role("writer")};'
            f'reviewer={self.llm_model_for_role("reviewer")};'
            f'parser={self.llm_model_for_role("parser")};'
            f'struct={self.llm_model_for_role("struct")};'
            f'formatter={self.llm_model_for_role("formatter")}'
        )

    @staticmethod
    def _model_matches_provider(model_name: str, provider: str) -> bool:
        normalized = (model_name or '').strip().lower()
        if provider == 'deepseek':
            return normalized.startswith('deepseek')
        if provider == 'gemini':
            return normalized.startswith('gemini')
        return False

    def validate_llm_routing_strict(self) -> None:
        api_base = self.effective_llm_api_base()
        api_key = self.effective_llm_api_key()
        if not api_base:
            raise ValueError('LLM_API_BASE must be configured (strict mode)')
        if not api_base.startswith('http://') and not api_base.startswith('https://'):
            raise ValueError('LLM_API_BASE must start with http:// or https://')
        if not api_key or api_key == 'replace_me':
            raise ValueError('LLM_API_KEY must be configured with a real key (strict mode)')

        provider = self.active_llm_provider()
        role_model_pairs = {
            'writer': self.llm_model_writer,
            'reviewer': self.llm_model_reviewer,
            'struct': self.llm_model_struct,
            'parser': self.llm_model_parser,
            'formatter': self.llm_model_formatter
        }
        for role, model_name in role_model_pairs.items():
            if not (model_name or '').strip():
                raise ValueError(f'LLM_MODEL_{role.upper()} must be configured (strict mode)')
            if not self._model_matches_provider(model_name, provider):
                raise ValueError(
                    f'LLM_MODEL_{role.upper()}="{model_name}" does not match LLM_PROVIDER="{provider}"'
                )


settings = Settings()
settings.validate_llm_routing_strict()
