#!/usr/bin/env bash
set -euo pipefail

mkdir -p _site/data _site/data/market _site/data/stocks
cp index.html _site/
cp -r assets _site/
[ -f manifest.webmanifest ] && cp manifest.webmanifest _site/ || echo "Không có manifest.webmanifest, bỏ qua"
if [ -d icons ] && compgen -G "icons/*.png" > /dev/null; then mkdir -p _site/icons && cp icons/*.png _site/icons/; fi

[ -f data/data.json ] && cp data/data.json _site/data/ || echo "Không có data.json, bỏ qua"
[ -f data/companies.json ] && cp data/companies.json _site/data/ || echo "Không có companies.json, bỏ qua"
[ -f data/company_ai.json ] && cp data/company_ai.json _site/data/ || echo "Không có company_ai.json, bỏ qua"
[ -f data/overview_ai.json ] && cp data/overview_ai.json _site/data/ || echo "Không có overview_ai.json, bỏ qua"
[ -f data/forecast_ai.json ] && cp data/forecast_ai.json _site/data/ || echo "Không có forecast_ai.json, bỏ qua"
[ -f data/news_feed.json ] && cp data/news_feed.json _site/data/ || echo "Không có news_feed.json, bỏ qua"

# Allowlist rõ ràng cho data/market/ (tránh tự động public file JSON nội bộ như ai_stats.json)
for f in ai_outlook.json ai_outlook_history.json baskets.json baskets_history.json derived.json fred.json status.json wichart.json; do
  [ -f "data/market/$f" ] && cp "data/market/$f" _site/data/market/ || true
done
# data/stocks/: chỉ copy index.json và file mã cổ phiếu/chỉ số viết hoa (bỏ qua file nội bộ chữ thường/gạch dưới)
if [ -d data/stocks ]; then
  [ -f data/stocks/index.json ] && cp data/stocks/index.json _site/data/stocks/ || true
  for p in data/stocks/*.json; do
    [ -f "$p" ] || continue
    base="$(basename "$p")"
    if [[ "$base" =~ ^[A-Z0-9]+\.json$ ]]; then
      cp "$p" _site/data/stocks/
    fi
  done
fi
[ -f market/wichart_keys.json ] && cp market/wichart_keys.json _site/data/market/ || echo "Không có wichart_keys.json, bỏ qua"

touch _site/.nojekyll
