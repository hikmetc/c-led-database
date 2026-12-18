#!/usr/bin/env bash
# EFLM Database Manager — Antigravity CLI (agy) kurulum ve AI Pro kota yapılandırması
# Bu betik:
#   1. Google Antigravity CLI'yi (~/.local/bin/agy) kurar (Node veya API anahtarı gerekmez).
#   2. Claude Desktop'taki PubMed ve Crossref MCP sunucularını ~/.gemini/config/mcp_config.json
#      dosyasına kopyalar (Claude yapılandırmasına dokunmaz).
#   3. Ücretli API kullanımını (GEMINI_API_KEY) engellemek için ayarları denetler.
#   4. Google AI Pro hesabınızla tek seferlik OAuth girişi için `agy` oturumunu başlatır.
set -euo pipefail

echo "==> 1/4 Antigravity CLI (agy) kontrol ediliyor..."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v agy >/dev/null 2>&1; then
  echo "Antigravity CLI indiriliyor ve kuruluyor (~/.local/bin/agy)..."
  curl -fsSL https://antigravity.google/cli/install.sh | bash
  export PATH="$HOME/.local/bin:$PATH"
else
  echo "Antigravity CLI zaten kurulu: $(command -v agy)"
fi

if ! grep -q '\.local/bin' "$HOME/.zshrc" 2>/dev/null; then
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
  echo "~/.local/bin yolu ~/.zshrc dosyasına eklendi."
fi

echo "==> 2/4 PubMed ve Crossref MCP sunucuları Antigravity'ye aktarılıyor..."
python3 - << 'PY'
import json, os

claude_cfg = os.path.expanduser("~/Library/Application Support/Claude/claude_desktop_config.json")
agy_mcp = os.path.expanduser("~/.gemini/config/mcp_config.json")

servers = {}
if os.path.isfile(claude_cfg):
    try:
        all_srv = json.load(open(claude_cfg, encoding="utf-8")).get("mcpServers", {})
        for k in ("pubmed-search", "crossref-search"):
            if k in all_srv:
                servers[k] = all_srv[k]
    except Exception as e:
        print(f"Uyarı: Claude MCP yapılandırması okunamadı: {e}")

os.makedirs(os.path.dirname(agy_mcp), exist_ok=True)
existing = {}
if os.path.isfile(agy_mcp):
    try:
        existing = json.load(open(agy_mcp, encoding="utf-8"))
    except Exception:
        existing = {}
existing.setdefault("mcpServers", {}).update(servers)
with open(agy_mcp, "w", encoding="utf-8") as fh:
    json.dump(existing, fh, indent=2)
os.chmod(agy_mcp, 0o600)
print(f"MCP sunucuları yazıldı ({agy_mcp}): {', '.join(sorted(servers.keys())) or 'bulunamadı'}")
PY

echo "==> 3/4 Ek ücret koruması (sadece Google AI Pro kotası) denetleniyor..."
python3 - << 'PY'
import json, os

st_path = os.path.expanduser("~/.gemini/antigravity-cli/settings.json")
os.makedirs(os.path.dirname(st_path), exist_ok=True)
st = {}
if os.path.isfile(st_path):
    try:
        st = json.load(open(st_path, encoding="utf-8"))
    except Exception:
        st = {}
# Ücretli Gemini Developer API moduna düşmesini engelle
if st.get("modelProvider") == "gemini":
    st.pop("modelProvider", None)
    with open(st_path, "w", encoding="utf-8") as fh:
        json.dump(st, fh, indent=2)
    print("Not: settings.json içindeki ücretli API provider ayarı kaldırıldı.")
print("Tamam: Manager zaten her oturumda GEMINI_API_KEY / GOOGLE_API_KEY değişkenlerini temizler.")
PY

echo "==> 4/4 Kurulum doğrulanıyor..."
agy --version
echo ""
echo "Şimdi Google AI Pro hesabınızla giriş yapmak için 'agy' başlatılacak."
echo "Giriş yaptıktan sonra:"
echo "  1) /config yazıp 'Use AI Credits' ayarının OFF (kapalı) olduğunu doğrulayın (ek ücret olmaması için)."
echo "  2) Ctrl+D ile çıkın ve EFLM Manager uygulamasını yeniden başlatın."
echo ""
exec agy
