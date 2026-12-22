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

if compgen -G "data/market/*.json" > /dev/null; then
  cp data/market/*.json _site/data/market/
else
  echo "Không có data/market/*.json, bỏ qua"
fi
if compgen -G "data/stocks/*.json" > /dev/null; then
  cp data/stocks/*.json _site/data/stocks/
else
  echo "Không có data/stocks/*.json, bỏ qua"
fi
# ai_stats.json (bảng thống kê cho AI, ~60KB) chỉ dùng trong workflow, web không đọc -> không đưa lên site
rm -f _site/data/market/ai_stats.json
[ -f market/wichart_keys.json ] && cp market/wichart_keys.json _site/data/market/ || echo "Không có wichart_keys.json, bỏ qua"

touch _site/.nojekyll
