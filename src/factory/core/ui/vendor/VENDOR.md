# Vendored browser libraries

The board and the hub are written with [Preact](https://preactjs.com/) components and
[htm](https://github.com/developit/htm) templates. The files are committed here so that nothing is
fetched when the factory runs, and there is no build step.

| File | Package | Version | MIT / Apache-2.0 |
|---|---|---|---|
| `preact.mjs` | `preact` `dist/preact.mjs` | 11.3.0 | MIT (`LICENSE-preact`) |
| `hooks.mjs` | `preact` `hooks/dist/hooks.mjs` | 11.3.0 | MIT (`LICENSE-preact`) |
| `htm.mjs` | `htm` `dist/htm.mjs` | 3.1.1 | Apache-2.0 (`LICENSE-htm`) |

Source: the npm registry (`npm pack preact@11.3.0 htm@3.1.1`). The tarballs matched npm's own integrity values:

- `preact-11.3.0.tgz` `sha512-wVrk8JgYg6prRFvdGssPI+ZDFNKc5sAlihtovQ/9ZiLYgqctQMGCzlXuPUeYuAO7WwjTPLhvsrD+xMrHZqdKfg==`
- `htm-3.1.1.tgz` `sha512-983Vyg8NwUE7JkZ6NmOqpCZ+sh1bKv2iYTlUkzlWmA5JD2acKoxd4KVxbMmxX/85mtfdnDmTFoNKcg5DGAvxNQ==`

The only change to the files: the last line, `//# sourceMappingURL=...`, is removed (the maps are not
shipped, so the browser would ask for a file that is not there). SHA-256 of the files as committed
(a test checks them, so an edit by hand is noticed):

```
3185ac4cdac8f2ac8088b68098519f43f52a11ab0e306ee5205fd4c5f61f40b3  preact.mjs
e1512a9f045727f9304ee26cdfda461339a50d40aa19eabe86972c13f2dad844  hooks.mjs
ab33dd3f38059b9be4d5f5350128eefb2356639c4e0bbe9d9e8b3ba75847e9e4  htm.mjs
```

To update: pack the new versions, copy the three files, remove the last line, put the new versions and
hashes here, and run `bin/factory test`.
