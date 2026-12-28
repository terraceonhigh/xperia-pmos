/* Appended to the driver functions by check_recovery.sh. */
static void check_tx(enum wake_reason reason)
{
	struct tx_pipe pipe = { .length = 32 };
	struct qcom_glink glink = { .tx_pipe = &pipe };
	int expected = reason == SPACE ? 0 : -EIO;

	wake = reason;
	assert(qcom_glink_tx(&glink, NULL, 8, NULL, 0, false) == -EAGAIN);
	assert(glink.waits == 0 && glink.writes == 0);
	assert(qcom_glink_tx(&glink, NULL, 8, NULL, 0, true) == expected);
	assert(glink.waits == 1 && glink.writes == (reason == SPACE));
}

int main(void)
{
	struct sockaddr_qrtr peer = { 0 };
	struct tx_pipe pipe = { .length = 32 };
	struct qcom_glink glink = { .tx_pipe = &pipe, .space = 32 };

	check_tx(SPACE);
	check_tx(ABORT);
	check_tx(BOTH);
	qcom_glink_native_remove(&glink);
	assert(glink.drained);
	assert(qcom_glink_tx(&glink, NULL, 8, NULL, 0, true) == -EIO);
	assert(!glink.writes && !glink.waits);

	assert(announce_servers(&peer) == 0 && sent == 5);
	sent = 0;
	errors[0] = -EAGAIN;
	errors[2] = -ENOMEM;
	assert(announce_servers(&peer) == -EAGAIN && sent == 5);
	sent = 0;
	errors[0] = -EIO;
	assert(announce_servers(&peer) == -EIO && sent == 1);
	sent = 0;
	errors[0] = -ENODEV;
	assert(announce_servers(&peer) == 0 && sent == 1);
	puts("GLINK transmit and QRTR announcement cases passed");
	return 0;
}
