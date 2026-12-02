---
---

# Pinedance's One Fine Story

분야별 대표 프로젝트 큐레이션입니다. 전체 공개 서비스와 아카이브는 [{{ catalog_meta.site_name }}]({{ catalog_meta.base_url }}){ target="_blank" rel="noopener noreferrer" }에서 확인할 수 있습니다.

{% for section in showcase_sections %}
## {{ section.label }}

{% if section.description %}
{{ section.description }}

{% endif %}
{% for item in section.items %}
{% include "showcase_item.html" %}

{% endfor %}
{% endfor %}
## More Projects & Links

아카이브와 실험 데모를 포함한 전체 공개 프로젝트({{ catalog_meta.public_count }}개) 및 서비스별 단축 URL·QR 코드는 링크 디렉터리에서 관리합니다.

[:octicons-link-24: {{ catalog_meta.site_name }} 전체 보기]({{ catalog_meta.base_url }}){ .md-button .md-button--primary target="_blank" rel="noopener noreferrer" }
