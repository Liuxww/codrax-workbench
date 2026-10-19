"""Diagnostic-only patched copies of protected sources (never product files)."""
import pathlib
import sys

MODE = sys.argv[1]
SOURCE = pathlib.Path('native/unit_sources.cpp')
target = pathlib.Path('a03-m01-build/diag-src/unit_sources_diag.cpp')
text = SOURCE.read_text(encoding='utf-8')

COUNT_CALL = '        const auto count=family_rows(store,family);'
BRANCH = ('        if(std::string(family)=="block_requests"&&!store.metadata_family("block_requests")) {\n'
          '            status="unavailable";reason="block_request_family_not_recorded_in_fact_asset";\n'
          '        } else if(std::string(family)=="block_requests"&&\n'
          '                block_quality&&block_quality->count("count")&&block_quality->at("count").integer()>0) {\n'
          '            status="partial";reason="block_request_endpoint_or_range_quality_issues";\n'
          '        } else if(direct) {')

if MODE == 'norows':
    if COUNT_CALL not in text:
        raise SystemExit('count anchor missing')
    text = text.replace(COUNT_CALL,
                        '        const auto count=std::string(family)=="block_requests"?std::uint64_t(0):'
                        'family_rows(store,family);', 1)
elif MODE == 'nobranch':
    if BRANCH not in text:
        raise SystemExit('branch anchor missing')
    text = text.replace(BRANCH, '        if(direct) {', 1)
elif MODE == 'nocoverage':
    old = ('                if(mutable_store->metadata.at("fact_family_coverage").null())\n'
           '                    mutable_store->metadata["fact_family_coverage"]=fact_family_coverage('
           '*mutable_store,actual_format,recovered);')
    if old not in text:
        raise SystemExit('coverage anchor missing')
    text = text.replace(old,
                        '                if(mutable_store->metadata.at("fact_family_coverage").null())\n'
                        '                    mutable_store->metadata["fact_family_coverage"]=Value::object();', 1)
else:
    raise SystemExit('unknown mode')

target.write_text(text, encoding='utf-8')
print('wrote', target, 'mode', MODE)
