# judgedjudge.com

Cloudflare Worker that serves judgedjudge.com from two R2 buckets:

- `SITE` (`judgedjudge-site`): HTML pages, CSS and other site files
- `DATA` (`judgedjudge-data`): ruling data, served under `/chain/`

The site's pages and data live in R2, not in this repo.

## Deploy

```
npx wrangler login
npx wrangler deploy
```

Set `CLOUDFLARE_ACCOUNT_ID` if your login has more than one account.
