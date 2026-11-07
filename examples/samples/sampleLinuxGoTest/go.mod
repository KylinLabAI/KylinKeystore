module kylinkeystore.sample.sampleLinuxGoTest

go 1.22

require (
	gitee.com/KylinLab/KylinKeystore/wrappers/go v0.0.0
	github.com/godbus/dbus/v5 v5.1.0
)

replace gitee.com/KylinLab/KylinKeystore/wrappers/go => ../../../wrappers/go
