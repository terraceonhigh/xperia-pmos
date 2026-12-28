// SPDX-License-Identifier: GPL-2.0-only
/* Xperia 10 III fixed full-resolution modes for the IMX486 and S5K4H7. */
#include <linux/clk.h>
#include <linux/delay.h>
#include <linux/firmware.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/module.h>
#include <linux/pm_runtime.h>
#include <linux/regulator/consumer.h>

#include <media/v4l2-cci.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-fwnode.h>
#include <media/v4l2-subdev.h>

#define PDX213_MODE_SELECT	CCI_REG8(0x0100)
#define PDX213_EXPOSURE		CCI_REG16(0x0202)
#define PDX213_GAIN		CCI_REG16(0x0204)
#define PDX213_FRAME_LENGTH	CCI_REG16(0x0340)

struct pdx213_mode {
	const char *name;
	u16 id_reg, id;
	u16 width, height;
	u16 line_length, frame_length;
	u16 exposure_default, margin;
	u16 gain_min, gain_max;
	u16 clock_delay_ms, reset_delay_ms;
	u16 table_size;
	u32 code, pixel_rate;
	s64 link_freq;
};

static const struct pdx213_mode imx486 = {
	.name = "imx486",
	.id_reg = 0x0016, .id = 0x0486,
	.width = 4032, .height = 3016,
	.line_length = 4350, .frame_length = 3182,
	.exposure_default = 3172, .margin = 10,
	.gain_min = 0, .gain_max = 480,
	.clock_delay_ms = 1, .reset_delay_ms = 10,
	.table_size = 468,
	.code = MEDIA_BUS_FMT_SRGGB10_1X10,
	.pixel_rate = 408000000,
	.link_freq = 510000000,
};

/* The two Samsung modules share timing but have separate CCI addresses. */
static const struct pdx213_mode s5k4h7 = {
	.name = "s5k4h7",
	.id_reg = 0x0019, .id = 0x0900,
	.width = 3264, .height = 2448,
	.line_length = 3504, .frame_length = 2530,
	.exposure_default = 2, .margin = 5,
	.gain_min = 32, .gain_max = 256,
	.clock_delay_ms = 10, .reset_delay_ms = 100,
	.table_size = 344,
	.code = MEDIA_BUS_FMT_SGRBG10_1X10,
	/* Frame timing uses the VT clock, independently of the CSI link. */
	.pixel_rate = 266000000,
	.link_freq = 362000000,
};

struct pdx213_reg {
	__be16 address;
	u8 value;
	u8 delay_ms;
} __packed;

struct pdx213_camera {
	struct v4l2_subdev sd;
	struct media_pad pad;
	struct v4l2_ctrl_handler ctrls;
	struct v4l2_ctrl *exposure;
	struct regmap *map;
	struct clk *xvclk;
	struct regulator *vdd;
	struct gpio_desc *reset;
	const struct pdx213_mode *mode;
	const struct pdx213_reg *table;
};

static struct pdx213_camera *to_camera(struct v4l2_subdev *sd)
{
	return container_of(sd, struct pdx213_camera, sd);
}

/* Check the entire local mode file before sending any register writes. */
static int pdx213_load_mode(struct pdx213_camera *cam)
{
	struct device *dev = cam->sd.dev;
	const struct pdx213_reg *table;
	const struct firmware *fw;
	const char *name;
	unsigned int i, delay = 0;
	int ret;

	ret = device_property_read_string(dev, "firmware-name", &name);
	if (ret)
		return ret;
	ret = request_firmware(&fw, name, dev);
	if (ret)
		return ret;

	ret = -EINVAL;
	if (fw->size != cam->mode->table_size || fw->size % sizeof(*table))
		goto out;

	table = (const struct pdx213_reg *)fw->data;
	for (i = 0; i < fw->size / sizeof(*table); i++) {
		u16 addr = be16_to_cpu(table[i].address);

		delay += table[i].delay_ms;
		if (table[i].delay_ms > 20 || delay > 100)
			goto out;
		if (CCI_REG8(addr) == PDX213_MODE_SELECT && table[i].value)
			goto out;
	}

	cam->table = devm_kmemdup(dev, table, fw->size, GFP_KERNEL);
	ret = cam->table ? 0 : -ENOMEM;
out:
	release_firmware(fw);
	return ret;
}

static int pdx213_power_on(struct device *dev)
{
	struct pdx213_camera *cam = to_camera(dev_get_drvdata(dev));
	int ret;

	ret = gpiod_set_value_cansleep(cam->reset, 1);
	if (ret)
		return ret;
	fsleep(1000);

	/* WL2864C enables VIO, VANA and VDIG from a single board signal. */
	ret = regulator_enable(cam->vdd);
	if (ret)
		return ret;
	fsleep(3000);

	ret = clk_prepare_enable(cam->xvclk);
	if (ret)
		goto disable_vdd;
	fsleep(cam->mode->clock_delay_ms * 1000);

	ret = gpiod_set_value_cansleep(cam->reset, 0);
	if (ret)
		goto disable_clock;
	fsleep(cam->mode->reset_delay_ms * 1000);

	return 0;

disable_clock:
	clk_disable_unprepare(cam->xvclk);
disable_vdd:
	regulator_disable(cam->vdd);
	return ret;
}

static int pdx213_power_off(struct device *dev)
{
	struct pdx213_camera *cam = to_camera(dev_get_drvdata(dev));
	int ret;

	gpiod_set_value_cansleep(cam->reset, 1);
	fsleep(1000);
	clk_disable_unprepare(cam->xvclk);
	fsleep(1000);
	ret = regulator_disable(cam->vdd);
	fsleep(1000);

	return ret;
}

static int pdx213_identify(struct pdx213_camera *cam)
{
	u64 id;
	int ret;

	ret = cci_read(cam->map, CCI_REG16(cam->mode->id_reg), &id, NULL);
	if (ret)
		return ret;
	if (id != cam->mode->id) {
		dev_err(cam->sd.dev, "unexpected %s module ID %#llx\n",
			cam->mode->name, id);
		return -ENODEV;
	}

	return 0;
}

static int pdx213_set_ctrl(struct v4l2_ctrl *ctrl)
{
	struct pdx213_camera *cam = container_of(ctrl->handler,
						struct pdx213_camera, ctrls);
	const struct pdx213_mode *mode = cam->mode;
	u32 reg, val = ctrl->val;
	int ret;

	switch (ctrl->id) {
	case V4L2_CID_VBLANK:
		reg = PDX213_FRAME_LENGTH;
		val += mode->height;
		ret = __v4l2_ctrl_modify_range(cam->exposure, 1,
					       val - mode->margin, 1,
					       mode->exposure_default);
		if (ret)
			return ret;
		break;
	case V4L2_CID_EXPOSURE:
		reg = PDX213_EXPOSURE;
		break;
	case V4L2_CID_ANALOGUE_GAIN:
		reg = PDX213_GAIN;
		break;
	default:
		return -EINVAL;
	}

	if (pm_runtime_get_if_in_use(cam->sd.dev) <= 0)
		return 0;

	ret = cci_write(cam->map, reg, val, NULL);
	pm_runtime_put(cam->sd.dev);
	return ret;
}

static const struct v4l2_ctrl_ops pdx213_ctrl_ops = {
	.s_ctrl = pdx213_set_ctrl,
};

static int pdx213_init_controls(struct pdx213_camera *cam)
{
	const struct pdx213_mode *mode = cam->mode;
	struct v4l2_fwnode_device_properties props;
	struct v4l2_ctrl_handler *hdl = &cam->ctrls;
	u16 hblank = mode->line_length - mode->width;
	u16 vblank = mode->frame_length - mode->height;
	struct v4l2_ctrl *link, *hbl;
	int ret;

	ret = v4l2_fwnode_device_parse(cam->sd.dev, &props);
	if (ret)
		return ret;

	ret = v4l2_ctrl_handler_init(hdl, 8);
	if (ret)
		return ret;

	link = v4l2_ctrl_new_int_menu(hdl, NULL, V4L2_CID_LINK_FREQ,
				      0, 0, &mode->link_freq);
	v4l2_ctrl_new_std(hdl, NULL, V4L2_CID_PIXEL_RATE, mode->pixel_rate,
			  mode->pixel_rate, 1, mode->pixel_rate);
	hbl = v4l2_ctrl_new_std(hdl, NULL, V4L2_CID_HBLANK,
				hblank, hblank, 1, hblank);
	v4l2_ctrl_new_std(hdl, &pdx213_ctrl_ops, V4L2_CID_VBLANK,
			  vblank, U16_MAX - mode->height, 1, vblank);
	cam->exposure = v4l2_ctrl_new_std(hdl, &pdx213_ctrl_ops,
					  V4L2_CID_EXPOSURE, 1,
					  mode->frame_length - mode->margin,
					  1, mode->exposure_default);
	v4l2_ctrl_new_std(hdl, &pdx213_ctrl_ops, V4L2_CID_ANALOGUE_GAIN,
			  mode->gain_min, mode->gain_max, 1, mode->gain_min);
	ret = v4l2_ctrl_new_fwnode_properties(hdl, NULL, &props);
	if (ret)
		return ret;

	link->flags |= V4L2_CTRL_FLAG_READ_ONLY;
	hbl->flags |= V4L2_CTRL_FLAG_READ_ONLY;
	cam->sd.ctrl_handler = hdl;
	cam->sd.state_lock = hdl->lock;
	return 0;
}

static int pdx213_init_state(struct v4l2_subdev *sd,
			     struct v4l2_subdev_state *state)
{
	const struct pdx213_mode *mode = to_camera(sd)->mode;
	struct v4l2_mbus_framefmt *fmt = v4l2_subdev_state_get_format(state, 0);

	fmt->width = mode->width;
	fmt->height = mode->height;
	fmt->code = mode->code;
	fmt->field = V4L2_FIELD_NONE;
	fmt->colorspace = V4L2_COLORSPACE_RAW;
	fmt->quantization = V4L2_QUANTIZATION_FULL_RANGE;
	fmt->xfer_func = V4L2_XFER_FUNC_NONE;
	return 0;
}

static int pdx213_enum_code(struct v4l2_subdev *sd,
			    struct v4l2_subdev_state *state,
			    struct v4l2_subdev_mbus_code_enum *code)
{
	if (code->index || code->pad)
		return -EINVAL;

	code->code = to_camera(sd)->mode->code;
	return 0;
}

static int pdx213_enum_size(struct v4l2_subdev *sd,
			    struct v4l2_subdev_state *state,
			    struct v4l2_subdev_frame_size_enum *size)
{
	const struct pdx213_mode *mode = to_camera(sd)->mode;

	if (size->index || size->pad || size->code != mode->code)
		return -EINVAL;

	size->min_width = size->max_width = mode->width;
	size->min_height = size->max_height = mode->height;
	return 0;
}

static int pdx213_set_fmt(struct v4l2_subdev *sd,
			  const struct v4l2_subdev_client_info *ci,
			  struct v4l2_subdev_state *state,
			  struct v4l2_subdev_format *fmt)
{
	/* A single native mode is available in both TRY and ACTIVE state. */
	return v4l2_subdev_get_fmt(sd, state, fmt);
}

static int pdx213_get_selection(struct v4l2_subdev *sd,
				const struct v4l2_subdev_client_info *ci,
				struct v4l2_subdev_state *state,
				struct v4l2_subdev_selection *sel)
{
	const struct pdx213_mode *mode = to_camera(sd)->mode;

	if (sel->pad)
		return -EINVAL;

	/* The module descriptions specify an eight-pixel border per side. */
	switch (sel->target) {
	case V4L2_SEL_TGT_NATIVE_SIZE:
		sel->r = (struct v4l2_rect){ 0, 0, mode->width + 16,
					     mode->height + 16 };
		return 0;
	case V4L2_SEL_TGT_CROP:
	case V4L2_SEL_TGT_CROP_DEFAULT:
	case V4L2_SEL_TGT_CROP_BOUNDS:
		sel->r = (struct v4l2_rect){ 8, 8, mode->width, mode->height };
		return 0;
	default:
		return -EINVAL;
	}
}

static int pdx213_enable_streams(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state,
				 u32 pad, u64 streams_mask)
{
	struct pdx213_camera *cam = to_camera(sd);
	unsigned int i;
	int ret;

	ret = pm_runtime_resume_and_get(sd->dev);
	if (ret)
		return ret;

	ret = pdx213_identify(cam);
	if (ret)
		goto power_down;

	for (i = 0; i < cam->mode->table_size / sizeof(*cam->table); i++) {
		const struct pdx213_reg *reg = &cam->table[i];

		ret = cci_write(cam->map, CCI_REG8(be16_to_cpu(reg->address)),
				reg->value, NULL);
		if (ret)
			goto power_down;
		if (reg->delay_ms)
			fsleep(reg->delay_ms * 1000);
	}

	ret = __v4l2_ctrl_handler_setup(&cam->ctrls);
	if (ret)
		goto power_down;
	ret = cci_write(cam->map, PDX213_MODE_SELECT, 1, NULL);
	if (!ret)
		return 0;

power_down:
	pm_runtime_put_sync_suspend(sd->dev);
	return ret;
}

static int pdx213_disable_streams(struct v4l2_subdev *sd,
				  struct v4l2_subdev_state *state,
				  u32 pad, u64 streams_mask)
{
	struct pdx213_camera *cam = to_camera(sd);

	if (cci_write(cam->map, PDX213_MODE_SELECT, 0, NULL))
		dev_warn(sd->dev, "standby failed, powering down\n");
	pm_runtime_put_sync_suspend(sd->dev);
	return 0;
}

static const struct v4l2_subdev_pad_ops pdx213_pad_ops = {
	.enum_mbus_code = pdx213_enum_code,
	.enum_frame_size = pdx213_enum_size,
	.get_fmt = v4l2_subdev_get_fmt,
	.set_fmt = pdx213_set_fmt,
	.get_selection = pdx213_get_selection,
	.enable_streams = pdx213_enable_streams,
	.disable_streams = pdx213_disable_streams,
};

static const struct v4l2_subdev_video_ops pdx213_video_ops = {
	.s_stream = v4l2_subdev_s_stream_helper,
};

static const struct v4l2_subdev_ops pdx213_ops = {
	.pad = &pdx213_pad_ops,
	.video = &pdx213_video_ops,
};

static const struct v4l2_subdev_internal_ops pdx213_internal_ops = {
	.init_state = pdx213_init_state,
};

static int pdx213_check_endpoint(struct pdx213_camera *cam)
{
	struct v4l2_fwnode_endpoint bus = {
		.bus_type = V4L2_MBUS_CSI2_DPHY,
	};
	struct fwnode_handle *ep;
	int ret;

	ep = fwnode_graph_get_next_endpoint(dev_fwnode(cam->sd.dev), NULL);
	if (!ep)
		return -EINVAL;
	ret = v4l2_fwnode_endpoint_alloc_parse(ep, &bus);
	fwnode_handle_put(ep);
	if (ret)
		return ret;

	if (bus.bus.mipi_csi2.num_data_lanes != 4 ||
	    bus.nr_of_link_frequencies != 1 ||
	    bus.link_frequencies[0] != cam->mode->link_freq)
		ret = -EINVAL;

	v4l2_fwnode_endpoint_free(&bus);
	return ret;
}

static int pdx213_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct pdx213_camera *cam;
	struct v4l2_subdev *sd;
	int ret;

	cam = devm_kzalloc(dev, sizeof(*cam), GFP_KERNEL);
	if (!cam)
		return -ENOMEM;

	cam->mode = device_get_match_data(dev);
	if (!cam->mode)
		return -ENODEV;

	sd = &cam->sd;
	v4l2_i2c_subdev_init(sd, client, &pdx213_ops);
	v4l2_i2c_subdev_set_name(sd, client, cam->mode->name, NULL);

	ret = pdx213_check_endpoint(cam);
	if (ret)
		return dev_err_probe(dev, ret, "invalid four-lane CSI endpoint\n");

	cam->map = devm_cci_regmap_init_i2c(client, 16);
	if (IS_ERR(cam->map))
		return dev_err_probe(dev, PTR_ERR(cam->map), "CCI setup failed\n");

	cam->xvclk = devm_v4l2_sensor_clk_get(dev, "xvclk");
	if (IS_ERR(cam->xvclk))
		return dev_err_probe(dev, PTR_ERR(cam->xvclk), "missing xvclk\n");
	if (clk_get_rate(cam->xvclk) != 24000000)
		return dev_err_probe(dev, -EINVAL, "expected 24 MHz xvclk\n");

	cam->vdd = devm_regulator_get(dev, "vdd");
	if (IS_ERR(cam->vdd))
		return dev_err_probe(dev, PTR_ERR(cam->vdd), "missing camera rail\n");

	cam->reset = devm_gpiod_get(dev, "reset", GPIOD_OUT_HIGH);
	if (IS_ERR(cam->reset))
		return dev_err_probe(dev, PTR_ERR(cam->reset), "missing reset\n");

	ret = pdx213_load_mode(cam);
	if (ret)
		return dev_err_probe(dev, ret, "unavailable or invalid mode file\n");

	ret = pdx213_power_on(dev);
	if (ret)
		return dev_err_probe(dev, ret, "power up failed\n");
	ret = pdx213_identify(cam);
	pdx213_power_off(dev);
	if (ret)
		return dev_err_probe(dev, ret, "sensor identification failed\n");

	ret = pdx213_init_controls(cam);
	if (ret)
		goto free_ctrls;

	sd->internal_ops = &pdx213_internal_ops;
	sd->flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
	sd->entity.function = MEDIA_ENT_F_CAM_SENSOR;
	cam->pad.flags = MEDIA_PAD_FL_SOURCE;
	ret = media_entity_pads_init(&sd->entity, 1, &cam->pad);
	if (ret)
		goto free_ctrls;

	ret = v4l2_subdev_init_finalize(sd);
	if (ret)
		goto clean_entity;

	pm_runtime_enable(dev);
	ret = v4l2_async_register_subdev_sensor(sd);
	if (!ret)
		return 0;

	pm_runtime_disable(dev);
	v4l2_subdev_cleanup(sd);
clean_entity:
	media_entity_cleanup(&sd->entity);
free_ctrls:
	v4l2_ctrl_handler_free(&cam->ctrls);
	return ret;
}

static void pdx213_remove(struct i2c_client *client)
{
	struct v4l2_subdev *sd = i2c_get_clientdata(client);
	struct device *dev = &client->dev;

	v4l2_async_unregister_subdev(sd);
	pm_runtime_disable(dev);
	if (!pm_runtime_status_suspended(dev)) {
		pdx213_power_off(dev);
		pm_runtime_set_suspended(dev);
	}
	v4l2_subdev_cleanup(sd);
	media_entity_cleanup(&sd->entity);
	v4l2_ctrl_handler_free(sd->ctrl_handler);
}

static DEFINE_RUNTIME_DEV_PM_OPS(pdx213_pm_ops, pdx213_power_off,
				 pdx213_power_on, NULL);

static const struct of_device_id pdx213_of_match[] = {
	{ .compatible = "sony,imx486", .data = &imx486 },
	{ .compatible = "samsung,s5k4h7", .data = &s5k4h7 },
	{ }
};
MODULE_DEVICE_TABLE(of, pdx213_of_match);

static struct i2c_driver pdx213_driver = {
	.driver = {
		.name = "pdx213-camera",
		.of_match_table = pdx213_of_match,
		.pm = pm_ptr(&pdx213_pm_ops),
	},
	.probe = pdx213_probe,
	.remove = pdx213_remove,
};
module_i2c_driver(pdx213_driver);

MODULE_DESCRIPTION("Sony Xperia 10 III IMX486 and S5K4H7 cameras");
MODULE_LICENSE("GPL");
