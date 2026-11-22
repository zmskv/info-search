cmake_minimum_required(VERSION 3.18)
project(MaiInformationRetrieval LANGUAGES C CXX)

include(CTest)
add_subdirectory(lab7-8)
if(BUILD_TESTING)
    find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter Development.Embed)
    add_subdirectory(tests)
endif()
