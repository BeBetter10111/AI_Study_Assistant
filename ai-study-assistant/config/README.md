Optional settings per service, one file each: `identity.env`, `study.env`, `learning.env`, `practice.env`,
`document_index.env` (`NAME=value` lines, not tracked by git). The names are the fields of
`services/<name>/app/config.py` in capitals. What `docker-compose.yml` sets itself wins over these files.
