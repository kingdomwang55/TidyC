# Contributed rule packs

This directory is for community-maintained rule examples and future opt-in packs.

The current application validates `*.yaml` files here with:

```bash
tidyc validate-rules
```

Built-in rules live one level up in `rules/`. Keep contributed rules conservative:
anything that may include user-authored data should be `medium` or `high`.
