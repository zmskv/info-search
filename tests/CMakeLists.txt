add_executable(course_tests support.cpp analysis_test.cpp search_cli_test.cpp)
target_compile_features(course_tests PRIVATE cxx_std_17)
target_compile_definitions(course_tests PRIVATE
    MAI_REPOSITORY="${PROJECT_SOURCE_DIR}"
    MAI_PYTHON="${Python3_EXECUTABLE}")
target_link_libraries(course_tests PRIVATE Python3::Python)

function(add_lab_tests lab title)
    foreach(scenario IN LISTS ARGN)
        set(test_name "${lab}.${scenario}")
        add_test(NAME "${test_name}" COMMAND course_tests "${test_name}")
        set_tests_properties("${test_name}" PROPERTIES LABELS "${title}" TIMEOUT 30)
    endforeach()
endfunction()

if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/crawler_test.cpp")
    target_sources(course_tests PRIVATE crawler_test.cpp)
    target_compile_definitions(course_tests PRIVATE MAI_HAS_CRAWLER_TESTS)
    add_lab_tests(lab1 "ЛР 1. Добыча корпуса документов"
        extract_html api_retry save_documents)
    add_lab_tests(lab2 "ЛР 2. Поисковый робот"
        dedup_and_filters redirect_filter resume_queue refresh_changes http_retries)
else()
    message(STATUS "Skipping lab 1 and lab 2 tests: tests/crawler_test.cpp is missing")
endif()
add_lab_tests(lab3 "ЛР 3. Токенизация"
    tokens options)
add_lab_tests(lab4 "ЛР 4. Стемминг"
    nouns verbs mixed_tokens stemmer_limits)
add_lab_tests(lab5 "ЛР 5. Закон Ципфа"
    ranks_and_frequencies empty_corpus)
add_lab_tests(lab7 "ЛР 7. Булев индекс"
    catalog_and_counts rejected_corrupt_index atomic_index_build empty_catalog)
add_lab_tests(lab8 "ЛР 8. Булев поиск"
    boolean_and_precedence unknown_and_complement phrase_boundary normalization_modes
    exact_forms_priority recover_after_syntax_error http_form_and_pages)
