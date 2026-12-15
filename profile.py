"""NFS server plus two groups of GPU client nodes, each group with its own
hardware type (default: A30 d7525 nodes and 4x A100 d8545 nodes at Wisconsin).

The NFS server uses a long-term dataset that persists across experiments.

Node naming and addressing are the same as the single-type profile, so existing
scripts keep working:
  * group A is node1 .. nodeA, and group B continues the numbering
    (nodeA+1 .. nodeA+B);
  * node N gets 10.10.3.N on the experiment LAN (set explicitly, so per-GPU
    agents can use 10.10.3.N0x without clashing);
  * the shared NFS directory is mounted at /mydata on all nodes.

Instructions:
Click on any node in the topology and choose the `shell` menu item."""

import geni.portal as portal
import geni.rspec.pg as pg
import geni.rspec.emulab as emulab

pc = portal.Context()
request = pc.makeRequestRSpec()

imageList = [
    ('urn:publicid:IDN+wisc.cloudlab.us+image+dynamicgpu-PG0:d7525Docker', 'UBUNTU 22.04 cuda12.8'),
    ('urn:publicid:IDN+wisc.cloudlab.us+image+dynamicgpu-PG0:NFS-2NIC.node2', 'K3S'),
    ('urn:publicid:IDN+wisc.cloudlab.us+image+dynamicgpu-PG0:kubernetes', 'UBUNTU 22.04 Kube'),
    ('urn:publicid:IDN+wisc.cloudlab.us+image+dynamicgpu-PG0:sys1', 'SYS'),
    ('urn:publicid:IDN+wisc.cloudlab.us+image+dynamicgpu-PG0:c240g5horovod1', 'c240g5horovod1'),
    ('urn:publicid:IDN+wisc.cloudlab.us+image+dynamicgpu-PG0:c240g5Docker', 'UBUNTU 22.04 cuda12.6'),
    ('urn:publicid:IDN+emulab.net+image+emulab-ops//UBUNTU22-64-STD', 'UBUNTU 22.04'),
]

# Do not change these unless you change the setup scripts too.
nfsServerName = "nfs"
nfsLanName    = "nfsLan"
nfsDirectory  = "/mydata"

# ---- group A -------------------------------------------------------------
pc.defineParameter("countA", "Group A: number of nodes",
                   portal.ParameterType.INTEGER, 8)
pc.defineParameter("typeA", "Group A: physical node type",
                   portal.ParameterType.NODETYPE, "d7525",
                   longDescription="Hardware type for group A (d7525 = 1x A30 at Wisconsin). "
                   "Leave empty to let the mapper choose.")
pc.defineParameter("imageA", "Group A: OS image",
                   portal.ParameterType.IMAGE, imageList[0], imageList)
pc.defineParameter("bsSizeA", "Group A: /localdata blockstore size (0 = none)",
                   portal.ParameterType.STRING, "300GB")

# ---- group B -------------------------------------------------------------
pc.defineParameter("countB", "Group B: number of nodes",
                   portal.ParameterType.INTEGER, 1)
pc.defineParameter("typeB", "Group B: physical node type",
                   portal.ParameterType.NODETYPE, "d8545",
                   longDescription="Hardware type for group B (d8545 = 4x A100-SXM4-40GB at Wisconsin). "
                   "Leave empty to let the mapper choose.")
pc.defineParameter("imageB", "Group B: OS image",
                   portal.ParameterType.IMAGE, imageList[0], imageList)
pc.defineParameter("bsSizeB", "Group B: /localdata blockstore size (0 = none)",
                   portal.ParameterType.STRING, "300GB")

# ---- shared --------------------------------------------------------------
pc.defineParameter("dataset", "Your dataset URN",
                   portal.ParameterType.STRING,
                   "urn:publicid:IDN+wisc.cloudlab.us:dynamicgpu-pg0+ltdataset+Dataset")
pc.defineParameter("linkSpeed", "Link Speed", portal.ParameterType.INTEGER, 0,
                   [(0, "Any"), (100000, "100Mb/s"), (1000000, "1Gb/s"),
                    (10000000, "10Gb/s"), (25000000, "25Gb/s"),
                    (100000000, "100Gb/s"), (200000000, "200Gb/s")],
                   longDescription="A specific link speed to use for the experiment LAN. "
                   "Normally the resource mapper chooses based on node availability.")

params = pc.bindParameters()

if params.countA < 0 or params.countB < 0:
    pc.reportError(portal.ParameterError("Node counts must be >= 0",
                                         ["countA", "countB"]))
if params.countA + params.countB < 1:
    pc.reportError(portal.ParameterError("Need at least one client node",
                                         ["countA", "countB"]))
if params.countA + params.countB > 250:
    pc.reportError(portal.ParameterError("At most 250 nodes (10.10.3.N addressing)",
                                         ["countA", "countB"]))
pc.verifyParameters()

# The NFS network.  All these options are required.
nfsLan = request.LAN(nfsLanName)
nfsLan.best_effort       = True
nfsLan.vlan_tagging      = True
nfsLan.link_multiplexing = True

# The NFS server.
nfsServer = request.RawPC(nfsServerName)
nfsServer.disk_image = 'urn:publicid:IDN+emulab.net+image+emulab-ops//UBUNTU22-64-STD'
nfsLan.addInterface(nfsServer.addInterface())
nfsServer.addService(pg.Execute(shell="sh", command="sudo /bin/bash /local/repository/nfs-server.sh"))

# Special node that represents the ISCSI device where the dataset resides.
dsnode = request.RemoteBlockstore("dsnode", nfsDirectory)
dsnode.dataset = params.dataset

dslink = request.Link("dslink")
dslink.addInterface(dsnode.interface)
dslink.addInterface(nfsServer.addInterface())
dslink.best_effort       = True
dslink.vlan_tagging      = True
dslink.link_multiplexing = True

# Experiment LAN shared by both groups.
link = request.LAN('link')
link.link_multiplexing = True
link.bandwidth = params.linkSpeed


def add_client(i, hwtype, image, bs_size):
    node = request.RawPC("node%d" % i)
    node.disk_image = image
    if hwtype:
        node.hardware_type = hwtype
    nfsLan.addInterface(node.addInterface())
    iface = node.addInterface("interface%d" % i)
    iface.bandwidth = params.linkSpeed
    iface.addAddress(pg.IPv4Address("10.10.3.%d" % i, "255.255.255.0"))
    link.addInterface(iface)
    if bs_size and bs_size.strip() not in ("0", "0GB", ""):
        bs = node.Blockstore("bs%d" % i, "/localdata")
        bs.size = bs_size.strip()
    node.addService(pg.Execute(shell="sh", command="sudo /bin/bash /local/repository/nfs-client.sh"))
    return node


i = 1
for _ in range(params.countA):
    add_client(i, params.typeA, params.imageA, params.bsSizeA)
    i += 1
for _ in range(params.countB):
    add_client(i, params.typeB, params.imageB, params.bsSizeB)
    i += 1

pc.printRequestRSpec(request)
