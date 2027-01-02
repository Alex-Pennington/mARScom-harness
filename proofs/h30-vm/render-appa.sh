# Renders gale-appa-tx.service with the installer's own appa_unit. Input: the radio table $TABLES/radios.json and
# $STATE/radio-side.done, made by drive.py. No function of the installer is replaced; no_radio_conf is the text of
# scripts/install.sh, read out of that file (sourcing the whole file would run the installer).
TREE=$1 OUT=$2
BASE=$HOME/.local/share/marscom-install
STATE=$HOME/.local/state/marscom-install
TABLES=/etc/greybeard-ale
GALE_DATA=$HOME/.local/share/greybeard-ale/private/rx-sched
RX_CONF=${RENDER_RX_CONF:-$GALE_DATA/gale-rx.conf}   # input: the VM conf with only its radio line made up (drive.py)
. "$TREE/scripts/install_modems.sh"
eval "$(sed -n '/^no_radio_conf() {/,/^}/p' "$TREE/scripts/install.sh")"
appa_wanted || { echo "appa_wanted is false (radio_station: $(radio_station && echo yes || echo no); radio_row: '$(usb_radio)')"; exit 1; }
appa_unit > "$OUT"
