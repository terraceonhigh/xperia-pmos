#!/bin/sh
# Exercise the board selector and the actual GPIO gate in a patched kernel tree.
set -eu
source=${1:?pass the patched kernel source directory}/drivers/mmc/core/slot-gpio.c
test -r "$source"
work=$(mktemp -d)
trap 'rm -f "$work/tray.c" "$work/tray"; rmdir "$work"' EXIT

{
	cat <<'EOF'
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#define __init
#define __ro_after_init
struct mmc_gpio { bool *uim2; bool uim2_lock; };
struct mmc_host {
	struct { struct mmc_gpio *handler_priv; int cd_irq; } slot;
	int present;
	bool detect;
};
#define delayed_work_pending(value) (*(value))
#define mutex_lock(lock) do { assert(!*(lock)); *(lock) = true; } while (0)
#define mutex_unlock(lock) do { assert(*(lock)); *(lock) = false; } while (0)
#define mmc_gpio_get_cd(host) ((host)->present)
#define gpiod_set_value_cansleep(desc, value) (*(desc) = (value))
EOF
	sed -n '/^static bool pdx213_board_a/,/^}/p; /^void mmc_gpio_set_uim2(/,/^}/p' "$source"
	cat <<'EOF'
int main(void)
{
	bool line = false;
	struct mmc_gpio ctx = { 0 };
	struct mmc_host host = { .slot = { &ctx, 183 }, .present = 1 };

	pdx213_board_id("D");
	assert(!pdx213_board_a);
	pdx213_board_id("AA");
	assert(!pdx213_board_a);
	pdx213_board_id("A");
	assert(pdx213_board_a);
	mmc_gpio_set_uim2(&host, true); /* No GPIO property. */
	ctx.uim2 = &line;
	mmc_gpio_set_uim2(&host, true);
	assert(line);
	mmc_gpio_set_uim2(&host, false); /* Card attached or host stopping. */
	assert(!line);
	for (int present = 0; present >= -1; present--) {
		host.present = present;
		line = true;
		mmc_gpio_set_uim2(&host, true);
		assert(!line);
	}
	host.present = 1;
	host.detect = true; /* Another tray edge invalidated the last probe. */
	line = true;
	mmc_gpio_set_uim2(&host, true);
	assert(!line);
	host.detect = false;
	mmc_gpio_set_uim2(&host, true);
	assert(line);
	host.slot.cd_irq = -1;
	mmc_gpio_set_uim2(&host, true);
	assert(!line && !ctx.uim2_lock);
	puts("Shared tray board and detection cases passed");
	return 0;
}
EOF
} > "$work/tray.c"
${CC:-cc} -Wall -Werror "$work/tray.c" -o "$work/tray"
"$work/tray"
