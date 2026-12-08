#!/bin/bash
# uso: gravar.sh <roteiro.py> <pasta-de-saída>
# Abre o QGIS num perfil limpo e temporário, em português e com aparência clara, roda o roteiro
# (que salva os quadros PNG em <pasta-de-saída>) e fecha sozinho. Variáveis do roteiro, como
# REC_MODE e FEIXE_ZIP, passam pelo ambiente.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
[ $# -eq 2 ] || { echo "uso: $0 <roteiro.py> <pasta-de-saída>" >&2; exit 2; }
ROTEIRO="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
mkdir -p "$2"; OUT="$(cd "$2" && pwd)"
QGIS="${QGIS:-/Applications/QGIS-LTR.app/Contents/MacOS/QGIS}"
PERFIS="$(mktemp -d)"; trap 'rm -rf "$PERFIS"' EXIT
mkdir -p "$PERFIS/profiles/gravacao/QGIS"
printf '[locale]\noverrideFlag=true\nuserLocale=pt_BR\n\n[qgis]\nshowTips=false\ncheckVersion=false\n' \
  > "$PERFIS/profiles/gravacao/QGIS/QGIS3.ini"
# -NSRequiresAquaSystemAppearance YES força o modo claro só neste processo, mesmo com o macOS
# em modo escuro (o QGIS também tenta abri-lo como arquivo e reclama no log, sem efeito).
cd "$DIR"
REC_DIR="$DIR" REC_OUT="$OUT" "$QGIS" --profiles-path "$PERFIS" --profile gravacao --nologo --noversioncheck \
  --lang pt_BR --code "$ROTEIRO" -NSRequiresAquaSystemAppearance YES > "$OUT/qgis.log" 2>&1
ls "$OUT"/*.png
