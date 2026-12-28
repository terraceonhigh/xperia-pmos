/* Minimal transport model for check_recovery.sh. No kernel headers required. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

struct tx_pipe { unsigned int length; };
struct glink_channel { bool intent_aborted; };
struct qcom_glink {
	struct tx_pipe *tx_pipe;
	bool abort_tx, sent_read_notify;
	unsigned int space, writes, waits;
	bool tx_avail_notify, drained;
	struct glink_channel lcids[1], rcids[1];
};

enum wake_reason { SPACE, ABORT, BOTH };
static enum wake_reason wake;

static void wake_sender(struct qcom_glink *glink)
{
	assert(glink->sent_read_notify);
	assert(++glink->waits == 1);
	glink->abort_tx = wake != SPACE;
	glink->space = wake == ABORT ? 0 : glink->tx_pipe->length;
}

#define READ_ONCE(value) (value)
#define WRITE_ONCE(target, value) ((target) = (value))
#define spin_lock_irqsave(lock, flags) ((flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(flags))
#define qcom_glink_tx_avail(g) ((g)->space)
#define qcom_glink_tx_write(g, ...) ((g)->writes++)
#define qcom_glink_tx_kick(g) ((void)(g))
#define qcom_glink_send_read_notify(g) ((void)(g))
#define wait_event_timeout(queue, ready, ticks) do { \
	wake_sender(glink); \
	assert(ready); \
} while (0)

/* A receive worker can be waiting for either TX space or an intent.
 * Draining that worker before waking both waiters would hang teardown.
 */
#define wake_up_all(queue) (*(queue) = true)
#define idr_for_each_entry(ids, channel, i) \
	for ((i) = 0; (i) < 1 && ((channel) = &(*(ids))[i]); (i)++)
#define qcom_glink_intent_req_abort(channel) ((channel)->intent_aborted = true)
#define device_for_each_child(...) 0
#define dev_warn(...) assert(0)
#define kref_put(...) ((void)0)
#define idr_destroy(...) ((void)0)

static void qcom_glink_cancel_rx_work(struct qcom_glink *glink)
{
	assert(glink->abort_tx && glink->tx_avail_notify);
	assert(glink->lcids[0].intent_aborted);
	glink->drained = true;
}

struct sockaddr_qrtr { unsigned int sq_node; };
struct qrtr_server { unsigned int service; };
struct qrtr_node { struct qrtr_server servers[5]; };
static struct qrtr_node local;
static struct { int local_node; } qrtr_ns;
static int errors[5], sent;

#define pr_err(...) ((void)0)
#define pr_err_ratelimited(...) ((void)0)
#define xa_for_each(a, i, p) for ((i) = 0; (i) < 5 && ((p) = &(*(a))[i]); (i)++)

static struct qrtr_node *node_get(int id)
{
	return &local;
}

static int service_announce_new(struct sockaddr_qrtr *peer, struct qrtr_server *server)
{
	assert(server == &local.servers[sent]);
	return errors[sent++];
}
