# www.pinedance.click

개인 메인 홈페이지(`www.pinedance.click`) 소스 저장소입니다. Material for MkDocs와 `mkdocs-macros-plugin` 기반으로 동작합니다.

## SSoT / SoC 구조

- **카탈로그 스냅샷 (`data/catalog.json`)**: `https://link.pinedance.click/catalog.json`의 공개(`visibility: "public"`) 항목과 `category`·`featured` 분류를 그대로 소비하는 로컬 스냅샷입니다.
- **표시 오버라이드 (`data/showcase.yaml`)**: URL·카테고리를 중복 선언하지 않고, `catalog_source_url`, `exclude_slugs`, `www` 전용 스크린샷(`image`)·`tech_stack`·`copyright`만 관리합니다.
- **프로필 단일 정본 (`docs/aboutme.md`)**: 개인 소개와 연락처의 단일 정본입니다. 전체 공개 서비스 목록·단축 URL·QR 코드는 `link.pinedance.click`으로 위임합니다.

## 로컬 실행 및 검증

```bash
uv sync --locked --all-extras --dev
uv run python -m unittest discover -s tests -v
uv run mkdocs build --strict
uv run mkdocs serve
```

## 카탈로그 동기화 및 스냅샷

```bash
# 원격 link.pinedance.click/catalog.json 검증 및 data/catalog.json 동기화
uv run python scripts/sync_catalog.py
uv run python scripts/sync_catalog.py --file data/catalog.json --dry-run

# 대표작 URL 기준 스크린샷 재생성 (Playwright Chromium 설치 필요)
# 리눅스 headless 환경에서는 한글 깨짐 방지를 위해 한국어 폰트(fonts-noto-cjk 또는 ~/.local/share/fonts/noto-cjk)가 필요합니다.
uvx --from playwright playwright install chromium
uv run --with playwright python scripts/capture_snapshots.py
uv run --with playwright python scripts/capture_snapshots.py --missing-only
uv run --with playwright python scripts/capture_snapshots.py --slug blog
```
