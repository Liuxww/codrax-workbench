"""Small reviewed step/source bindings. No category-wide citation fallback."""
import re


RULES = (
    (r"Baseline\s*Profile", "Android Baseline Profiles overview",
     "https://developer.android.com/topic/performance/baselineprofiles/overview"),
    (r"Startup\s*Profile", "Android Startup Profiles overview",
     "https://developer.android.com/topic/performance/startupprofiles/overview"),
    (r"VkPipelineCache|vkGetPipelineCacheData", "Vulkan Pipeline Cache",
     "https://docs.vulkan.org/guide/latest/pipeline_cache.html"),
)


def bind_step_references(solution):
    """Bind only named techniques covered by reviewed primary documentation.

    These citations establish the technique, not claimed device-specific gains.
    Ignore unverified model URLs; a matching category alone never qualifies.
    """
    refs = solution.setdefault('reference_materials', [])
    known = {r.get('url') for r in refs}
    for action in solution.get('actions', []):
        urls = []
        for pattern, title, url in RULES:
            if re.search(pattern, action.get('change', ''), re.I):
                if url not in known:
                    refs.append({'kind': 'documentation', 'title': title, 'url': url,
                                 'note': '步骤所述技术的官方说明，不代表当前设备收益验证'})
                    known.add(url)
                urls.append(url)
        action['reference_urls'] = urls[:3]
