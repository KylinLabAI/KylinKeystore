cmake_minimum_required(VERSION 3.5.0)
project(kylinkeystore_arkts)

set(CMAKE_C_STANDARD 99)

# Rebuilds the same module `scripts/build.py build --platform ohos-arm64 --lang
# arkts` produces. The core shared library is NOT built here: it comes from the
# ohos-arm64 core slice. Point KYLINKEYSTORE_LIB_DIR at the extracted slice's
# `lib/` directory (defaults to the wrapper's own `libs/arm64-v8a/`).
if (NOT DEFINED KYLINKEYSTORE_LIB_DIR)
  set(KYLINKEYSTORE_LIB_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../libs/arm64-v8a)
endif ()

add_library(kylinkeystore_arkts SHARED kylinkeystore_napi.c)
target_include_directories(kylinkeystore_arkts PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}/../include)
target_link_libraries(kylinkeystore_arkts PUBLIC
  libace_napi.z.so
  ${KYLINKEYSTORE_LIB_DIR}/libkylinkeystore.so)
