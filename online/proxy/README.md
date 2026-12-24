# NIKKE RU sqlite3 proxy (clean-room)

`sqlite3.dll` is a small clean-room proxy for the custom `sqlite3.dll` shipped
with the NIKKE PC client. It exports all 285 functions of the original library
with the same names and ordinals:

- `sqlite3_open`, `sqlite3_open16`, `sqlite3_open_v2` are implemented by the
  proxy;
- `sqlite3_deserialize` is implemented by the proxy (optional swap hook via
  `map.txt`);
- every other export is a linker forwarder to `sqlite3_orig.dll`.

The proxy reads `sqlite_proxy.ini` next to itself:

```ini
TranslationDir=C:\path\to\db
LogPath=C:\path\to\sqlite_proxy.log
```

For `sqlite3_open*` calls it maps a game file to `<TranslationDir>\<stem>.db`
when that file exists, and passes every other path (`:memory:`, `file:...`,
`ndb:` hashed files without a translation, etc.) to the original library.

`sqlite3_orig.dll` is loaded from the proxy directory or by the standard DLL
search path. The proxy never modifies game files.

## Build

Requirements: [Zig](https://ziglang.org/download/) 0.17.x (bundles a C compiler
and linker) or any `x86_64-windows-gnu` C toolchain with a `.def`-capable linker.

```powershell
zig cc -target x86_64-windows-gnu -O2 -Wall -Wextra -shared `
  -o build\sqlite3.dll sqlite3_ru_proxy.c sqlite3_ru_proxy.def
```

The prebuilt `sqlite3.dll` in this directory was produced with that command.

## License

MIT — see the repository `LICENSE`. The proxy contains no code from the
original SQLite library or from any third-party proxy; it only forwards calls
to the user's own `sqlite3.dll` copy at runtime.
