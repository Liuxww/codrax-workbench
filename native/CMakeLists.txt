cmake_minimum_required(VERSION 3.15)
project(perfsage_intervals LANGUAGES CXX)
set(PERFSAGE_PUBLIC_MECHANISM_SOURCE public_mechanisms.cpp)
add_library(perfsage_intervals SHARED interval_ops.cpp interval_sets.cpp state_queries.cpp span_queries.cpp point_queries.cpp function_tree.cpp function_load.cpp frequency_queries.cpp thread_names.cpp line_filter.cpp text_replacements.cpp sequence_matching.cpp decision_projection.cpp analysis_core.cpp trace_engine.cpp mechanism_investigation.cpp supplementary_work.cpp scenario_investigation.cpp investigation_tree.cpp frame_engine.cpp trace_lexer.cpp sys_decoder.cpp)
target_sources(perfsage_intervals PRIVATE ${PERFSAGE_PUBLIC_MECHANISM_SOURCE}
  public_lifecycle.cpp pair_admission.cpp diagnostic_counters.cpp fence_chain.cpp
  fact_store.cpp analysis_evidence.cpp analysis_dependencies.cpp analysis_session.cpp)
target_compile_features(perfsage_intervals PRIVATE cxx_std_17)
find_package(Threads REQUIRED)
target_link_libraries(perfsage_intervals PRIVATE Threads::Threads ${CMAKE_DL_LIBS})
if(MSVC)
  target_compile_options(perfsage_intervals PRIVATE /W4 /WX)
else()
  target_compile_options(perfsage_intervals PRIVATE -Wall -Wextra -Werror)
endif()

# Complete production unit: no placeholder implementations or parser-only fallback.
set(PERFSAGE_UNIT_SOURCES analysis_unit.cpp unit_json.cpp unit_clock.cpp unit_business.cpp unit_continuation.cpp unit_sources.cpp unit_scopes.cpp
  unit_investigation.cpp unit_verdict_projection.cpp unit_comparison.cpp unit_operations.cpp unit_population.cpp
  unit_content_paths.cpp unit_presentation.cpp)
foreach(source IN LISTS PERFSAGE_UNIT_SOURCES)
  if(NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${source}")
    message(FATAL_ERROR "Complete native unit module not delivered: ${source}")
  endif()
endforeach()
target_sources(perfsage_intervals PRIVATE ${PERFSAGE_UNIT_SOURCES})
