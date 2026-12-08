#!/bin/bash
# uso: montar.sh <pasta-das-gravações> [pasta-de-destino]
# Monta as imagens e GIFs do manual (manual/img/instalar) a partir dos quadros gravados por
# gravar.sh. Espera as subpastas tutorial, tutorial-zip, repo e zip; pula a que faltar, para
# dar para regravar só uma parte. Precisa de ffmpeg e sips (macOS).
set -euo pipefail
[ $# -ge 1 ] || { echo "uso: $0 <pasta-das-gravações> [pasta-de-destino]" >&2; exit 2; }
B="$(cd "$1" && pwd)"
O="${2:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)/manual/img/instalar}"
mkdir -p "$O"

# gif saída.gif escala quadro1.png quadro2.png ...  (1,6 s por quadro, 3 s no último)
gif() {
  local out=$1 sc=$2; shift 2
  local d; d=$(mktemp -d); local list=$d/l.txt n=$# i=0
  for f in "$@"; do
    i=$((i + 1)); echo "file '$f'" >> "$list"
    [ $i -eq $n ] && echo "duration 3" >> "$list" || echo "duration 1.6" >> "$list"
  done
  echo "file '${@: -1}'" >> "$list"
  ffmpeg -v error -y -f concat -safe 0 -i "$list" -vf "scale=iw*$sc:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=full[p];[b][p]paletteuse=dither=none" -loop 0 "$out"
  rm -rf "$d"
}
png() { sips -Z "$2" "$1" --out "$3" > /dev/null; }  # reduz para caber em $2 px de lado

if [ -d "$B/tutorial" ]; then
  T=$B/tutorial
  png "$T/02-remover-1.png" 560 "$O/passo2a-camada.png"
  png "$T/02-remover-2.png" 330 "$O/passo2b-remover.png"
  png "$T/03-menu-2.png" 330 "$O/passo3a-menu.png"
  png "$T/05-conectar-3.png" 520 "$O/passo5-usuario-senha.png"
  png "$T/07-salvar-2.png" 330 "$O/passo7-salvar.png"
fi
if [ -d "$B/tutorial-zip" ]; then
  png "$B/tutorial-zip/04z-aviso-1.png" 560 "$O/passo4z-aviso.png"
fi
if [ -d "$B/repo" ]; then
  R=$B/repo
  gif "$O/passo3b-opcoes.gif" 0.75 "$R/o0.png" "$R/o1.png" "$R/o2.png" "$R/o3.png"
  gif "$O/passo3c-repositorio.gif" 0.75 "$R/r0.png" "$R/r1.png" "$R/r2.png"
  gif "$O/passo4-instalar.gif" 0.75 "$R/i0.png" "$R/i1.png" "$R/i2.png" "$R/i3.png" "$R/i4.png"
  ffmpeg -v error -y -i "$R/c0.png" -vf 'scale=iw*0.75:-1:flags=lanczos' "$O/passo3d-conectado.png"
fi
if [ -d "$B/zip" ]; then
  Z=$B/zip
  gif "$O/passo4z-zip.gif" 0.75 "$Z/z0.png" "$Z/z1.png" "$Z/z2.png"
fi
ls -la "$O"
