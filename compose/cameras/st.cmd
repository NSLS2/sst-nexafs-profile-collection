# Screen camera: a stock synApps pvaDriver IOC (prjemian/synapps, areaDetector
# R3-11). pvaDriver takes its frames from an NTNDArray PV served by the
# nbs-sim camera bridge (camera-bridge pod, nbs-sim-camera), so the Stats,
# Image and HDF5 plugins work on the simulated image. The bridge posts a frame
# AcquireTime after cam1:Acquire rises. CAM_PREFIX and CAM_PVNAME come from
# the environment (compose/cameras/docker-compose.yml).
< /opt/synApps/support/areaDetector-R3-11/pvaDriver/iocs/pvaDriverIOC/iocBoot/iocPvaDriver/envPaths
errlogInit(20000)
dbLoadDatabase("$(TOP)/dbd/pvaDriverApp.dbd")
pvaDriverApp_registerRecordDeviceDriver(pdbbase)
epicsEnvSet("PREFIX", "$(CAM_PREFIX)")
epicsEnvSet("PORT",   "PVA")
epicsEnvSet("QSIZE",  "20")
epicsEnvSet("XSIZE",  "1024")
epicsEnvSet("YSIZE",  "1024")
epicsEnvSet("NCHANS", "2048")
epicsEnvSet("CBUFFS", "50")
epicsEnvSet("EPICS_DB_INCLUDE_PATH", "$(ADCORE)/db")
asynSetMinTimerPeriod(0.001)
pvaDriverConfig("$(PORT)", "$(CAM_PVNAME)", 0, 0, 0, 0)
dbLoadRecords("$(PVADRIVER)/db/pvaDriver.template","P=$(PREFIX),R=cam1:,PORT=$(PORT),ADDR=0,TIMEOUT=1")
NDStdArraysConfigure("Image1", 3, 0, "$(PORT)", 0)
dbLoadRecords("NDStdArrays.template", "P=$(PREFIX),R=image1:,PORT=Image1,ADDR=0,TIMEOUT=1,NDARRAY_PORT=$(PORT),TYPE=Int16,FTVL=SHORT,NELEMENTS=1048576")
< $(ADCORE)/iocBoot/commonPlugins.cmd
iocInit()
# Create missing directories (up to 8 levels) when a file path is set: the
# profile's camera classes (sst_base) write under
# <cycle>/<data_session>/assets/<camera>/%Y/%m/, which at the beamline exist
# already. Without this, staging fails with "does not exist on IOC".
dbpf("$(PREFIX)TIFF1:CreateDirectory", "-8")
dbpf("$(PREFIX)HDF1:CreateDirectory", "-8")
