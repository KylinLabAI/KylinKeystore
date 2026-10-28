{
  "targets": [
    {
      "target_name": "kylinkeystore",
      "sources": ["native/kylinkeystore.c"],
      "defines": ["NAPI_VERSION=8"],
      "cflags": ["-fvisibility=hidden"],
      "xcode_settings": {
        "GCC_SYMBOLS_PRIVATE_EXTERN": "YES"
      },
      "conditions": [
        ["OS=='linux'", {
          "libraries": ["-ldl"]
        }]
      ]
    }
  ]
}
