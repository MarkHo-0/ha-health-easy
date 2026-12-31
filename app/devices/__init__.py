from . import er307uwb, fg2415lb


DEVICE_MODULES = {
    module.DEVICE["model"]: module
    for module in (fg2415lb, er307uwb)
}
DEVICE_MODULES_BY_KIND = {
    module.DEVICE["kind"]: module
    for module in (fg2415lb, er307uwb)
}