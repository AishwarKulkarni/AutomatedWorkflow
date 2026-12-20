"""Curated OpenAI-compatible gateway profiles."""
from providers.custom import CustomGatewayProvider

GATEWAYS = {
    "deepseek": ("DeepSeek", "https://api.deepseek.com/chat/completions", "deepseek-flash"),
    "vercel": ("Vercel AI Gateway", "https://ai-gateway.vercel.sh/v1/chat/completions", "openai/gpt-6.1-terra"),
    "trustedrouter": ("TrustedRouter", "https://api.trustedrouter.com/v1/chat/completions", "anthropic/claude-haiku-5.5"),
}


class GatewayProvider(CustomGatewayProvider):
    def __init__(self, provider_id, key, *, model="", opener=None):
        name, endpoint, default = GATEWAYS[provider_id]
        self.provider_id = provider_id
        self.display_name = name
        self.endpoint = endpoint
        super().__init__(endpoint.rsplit("/", 1)[0], model or default, api_key=key, opener=opener)

    def _chat_endpoint(self):
        return self.endpoint

    def _send_json(self, url, body):
        if self.provider_id == "deepseek":
            body = {**body, "thinking": {"type": "disabled"}}
        return super()._send_json(url, body)
