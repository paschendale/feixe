# scripts/dev/manual

Scripts que gravam as imagens e animações de `manual/img/instalar` (página "Instalar" do manual). Rodam no Mac, com o QGIS 3.40 LTR em `/Applications/QGIS-LTR.app` (outro caminho: `QGIS=...`), `ffmpeg` e `sips`. Cada gravação abre o QGIS num perfil limpo e temporário, em português e em modo claro, executa um roteiro que clica nas telas e salva quadros PNG com o alvo marcado em magenta, e fecha o QGIS sozinha. Não mexa no mouse enquanto o QGIS estiver aberto. Nenhum script usa usuário ou senha: o diálogo de login recebe `seu.usuario` e `********` só para aparecer preenchido na imagem.

| Script | O que faz |
|---|---|
| `gravar.sh` | Abre o QGIS no perfil temporário e roda um roteiro: `gravar.sh <roteiro.py> <pasta-de-saída>`. |
| `tutorial.py` | Primeira rodada: remover a camada antiga, menu Complementos, instalação pelo repositório de testes, login e Projeto › Salvar. Dela o manual usa `passo2a`, `passo2b`, `passo3a`, `passo5` e `passo7`. Base em `comum.py`. |
| `tutorial_zip.py` | Primeira rodada, outro perfil: instala o ZIP de `FEIXE_ZIP` e grava o aviso de segurança (`passo4z-aviso`). |
| `gerenciador.py` | Segunda rodada, telas do Gerenciador de Complementos. `REC_MODE=repo`: Opções, cadastro do repositório, repositório conectado e instalação pelo botão experimental (`passo3b`, `passo3c`, `passo3d`, `passo4`). `REC_MODE=zip`: aba do ZIP (`passo4z-zip`). Base em `sequencia.py`. |
| `montar.sh` | Monta os PNG e GIF finais a partir dos quadros e os grava em `manual/img/instalar`. |

## Como rodar

```bash
G=/tmp/feixe-manual   # qualquer pasta fora do repo
scripts/dev/manual/gravar.sh scripts/dev/manual/tutorial.py $G/tutorial
FEIXE_ZIP=~/Downloads/feixe-<versão>.zip scripts/dev/manual/gravar.sh scripts/dev/manual/tutorial_zip.py $G/tutorial-zip
REC_MODE=repo scripts/dev/manual/gravar.sh scripts/dev/manual/gerenciador.py $G/repo
REC_MODE=zip  scripts/dev/manual/gravar.sh scripts/dev/manual/gerenciador.py $G/zip
scripts/dev/manual/montar.sh $G
```

Para regravar só uma parte, grave só a subpasta dela: o `montar.sh` pula as que faltarem. As gravações instalam o plugin a partir de `https://paschendale.github.io/feixe/plugins-hml.xml`, então precisam de internet. Cada pasta de saída fica com `qgis.log` e o registro do roteiro (`log.txt` na primeira rodada, `run.txt` na segunda, com os textos dos botões lidos da tela): confira ali os nomes que o manual cita. O campo do ZIP na animação mostra `ZIP_MOSTRADO` (padrão `/Users/usuario/Downloads/feixe-0.1.0-rc.10.zip`), que não precisa existir.

Os tempos de espera dos roteiros foram ajustados numa máquina só; se um passo sair antes da tela abrir, aumente o tempo dele na lista do fim do roteiro.
