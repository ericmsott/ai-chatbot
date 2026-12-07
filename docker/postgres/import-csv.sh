#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

import_dir=${CSV_IMPORT_DIR:-/imports}
files=("$import_dir"/*.csv)
if (( ${#files[@]} == 0 )); then
    echo "Nenhum CSV encontrado em $import_dir." >&2
    exit 1
fi

generate_sql() {
    printf '%s\n' 'BEGIN;' 'SET standard_conforming_strings = on;' \
        "SELECT pg_advisory_xact_lock(hashtext('ai_chatbot_csv_import'));" \
        'CREATE EXTENSION IF NOT EXISTS vector;'

    local file stem suffix table header column path_sql
    local -a headers definitions
    local -A tables=()
    for file in "${files[@]}"; do
        stem=${file##*/}
        stem=${stem%.csv}
        if [[ $stem != *' - '* ]]; then
            echo "Nome de CSV sem o separador ' - ': $stem" >&2
            return 1
        fi
        suffix=${stem#* - }
        table=${suffix%% - *}
        if [[ ! $table =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; then
            echo "Nome de tabela inválido: $table" >&2
            return 1
        fi
        if [[ -v "tables[$table]" ]]; then
            echo "Mais de um CSV para a tabela $table." >&2
            return 1
        fi
        tables[$table]=1

        IFS= read -r header < "$file"
        header=${header%$'\r'}
        header=${header#$'\xef\xbb\xbf'}
        IFS=, read -r -a headers <<< "$header"
        definitions=()
        for column in "${headers[@]}"; do
            column=${column#\"}
            column=${column%\"}
            if [[ ! $column =~ ^[a-zA-Z_][a-zA-Z0-9_]{0,62}$ ]]; then
                echo "Nome de coluna inválido em $stem: $column" >&2
                return 1
            fi
            definitions+=("\"$column\" text")
        done
        if (( ${#definitions[@]} == 0 )); then
            echo "CSV sem cabeçalho: $stem" >&2
            return 1
        fi

        path_sql=${file//\'/\'\'}
        printf "SELECT to_regclass('public.%s') IS NULL AS needs_import\n" "$table"
        printf '%s\n' '\gset' '\if :needs_import'
        printf 'CREATE TABLE public."%s" (' "$table"
        (IFS=,; printf '%s' "${definitions[*]}")
        printf ');\nCOPY public."%s" FROM '\''%s'\'' WITH (FORMAT csv, HEADER true, ENCODING '\''UTF8'\'');\n' "$table" "$path_sql"
        printf '%s\n' '\endif'
    done

    printf '%s\n' 'COMMIT;'
}

sql=$(generate_sql)
PGPASSWORD="$POSTGRES_PASSWORD" psql --no-psqlrc --set=ON_ERROR_STOP=1 \
    --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" <<< "$sql"
