# slick-packages

Package recipes and repository index for **SlickOS** (`yoink`).

## Structure

- `packages/<name>/pkg.toml`: build recipe (`deps`, `makedeps`, `source_url`, `sha256`, `build`)
- `repo.json`: repository index consumed by `yoink sync`

## Generating `repo.json`

```bash
yoink --out-dir out/pkgs --repo repo.json repo-gen \
  --packages-dir packages \
  --recipe-base-url https://raw.githubusercontent.com/slick-os/slick-packages/main/packages
```
