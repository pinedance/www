# www.pinedance.click

개인 메인 홈페이지(`www.pinedance.click`) 소스 저장소입니다. Material for MkDocs와 `mkdocs-macros-plugin` 기반으로 동작합니다.

## SSoT / SoC 구조

- **라이브 카탈로그 우선 + 로컬 Fallback (`data/catalog.json`)**: `mkdocs build`·`mkdocs serve` 실행 시 `https://link.pinedance.click/catalog.json`을 우선 fetch해 `visibility: "public"` 항목과 `category`·`featured` 분류를 반영하고, 네트워크/HTTP 오류 시에만 로컬 스냅샷(`data/catalog.json`)으로 fallback합니다(`CATALOG_SOURCE=remote|local|remote-strict`, 기본값 `remote`). 단, 스키마·보안 위반은 fallback 없이 즉시 실패합니다.
- **표시 오버라이드 (`data/showcase.yaml`)**: URL·카테고리를 중복 선언하지 않고, `catalog_source_url`, `exclude_slugs`, `www` 전용 스크린샷(`image`)·`tech_stack`·`copyright`만 관리합니다.
- **프로필 단일 정본 (`docs/aboutme.md`)**: 개인 소개와 연락처의 단일 정본입니다. 전체 공개 서비스 목록·단축 URL·QR 코드는 `link.pinedance.click`으로 위임합니다.

## 로컬 실행 및 검증

```bash
uv sync --locked --all-extras --dev
uv run python -m unittest discover -s tests -v
uv run mkdocs build --strict                   # 기본값: 라이브 fetch + 로컬 fallback
CATALOG_SOURCE=local uv run mkdocs build --strict          # 오프라인 로컬 스냅샷 고정
CATALOG_SOURCE=remote-strict uv run mkdocs build --strict  # 라이브 fetch 실패 시 즉시 중단
uv run mkdocs serve
```

## 카탈로그 스냅샷 갱신 및 스크린샷

```bash
# fallback용 로컬 스냅샷(data/catalog.json) 수동 갱신 및 검증
uv run python scripts/sync_catalog.py
uv run python scripts/sync_catalog.py --file data/catalog.json --dry-run

# 대표작 URL 기준 스크린샷 재생성 (Playwright Chromium 설치 필요)
# 리눅스 headless 환경에서는 한글 깨짐 방지를 위해 한국어 폰트(fonts-noto-cjk 또는 ~/.local/share/fonts/noto-cjk)가 필요합니다.
uvx --from playwright playwright install chromium
uv run --with playwright python scripts/capture_snapshots.py
uv run --with playwright python scripts/capture_snapshots.py --missing-only
uv run --with playwright python scripts/capture_snapshots.py --slug blog
```
