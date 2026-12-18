#!/usr/bin/env python3
"""
Ловит бесплатную (Always Free) VM.Standard.A1.Flex в домашнем регионе Oracle Cloud.

  1. Один раз создаёт сеть: VCN, Internet Gateway, маршрут, правила 22/14800, публичную подсеть.
  2. В цикле пробует запустить инстанс во всех зонах (AD) по очереди, пока не получится.
  3. Перед каждой попыткой проверяет, что cfa-server ещё не существует, — дубликатов не будет.

Только Always Free: 1 OCPU / 6 ГБ A1, загрузочный диск по умолчанию (~47 ГБ из бесплатных 200).

    python oci_grab_a1.py               # сеть + бесконечный автоповтор
    python oci_grab_a1.py --setup-only  # только сеть
    python oci_grab_a1.py --once        # одна попытка по всем AD

Конфиг: ~/.oci/config (профиль DEFAULT).
"""
import argparse
import datetime
import os
import random
import sys
import time

import oci

NAME = "cfa-server"
VCN_NAME, SUBNET_NAME, IGW_NAME = "cfa-vcn", "cfa-subnet", "cfa-igw"
SHAPE = "VM.Standard.A1.Flex"
OCPUS, MEM_GB = 1, 6
OPEN_TCP_PORTS = [22, 14800]
SSH_PUB = os.path.expanduser("~/.ssh/cfa_oracle.pub")
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "oracle_instance.txt")


def log(*a):
    print(datetime.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def wait_state(get, ok=("AVAILABLE",), timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        r = get().data
        if r.lifecycle_state in ok:
            return r
        time.sleep(3)
    raise TimeoutError("resource did not become ready")


def ensure_network(net, comp):
    vcns = [v for v in net.list_vcns(comp).data if v.display_name == VCN_NAME and v.lifecycle_state == "AVAILABLE"]
    if vcns:
        vcn = vcns[0]
        log("VCN exists:", vcn.id[-12:])
    else:
        vcn = net.create_vcn(oci.core.models.CreateVcnDetails(
            compartment_id=comp, display_name=VCN_NAME, cidr_blocks=["10.0.0.0/16"], dns_label="cfavcn")).data
        vcn = wait_state(lambda: net.get_vcn(vcn.id))
        log("VCN created")

    igws = [g for g in net.list_internet_gateways(comp, vcn_id=vcn.id).data if g.lifecycle_state == "AVAILABLE"]
    if igws:
        igw = igws[0]
    else:
        igw = net.create_internet_gateway(oci.core.models.CreateInternetGatewayDetails(
            compartment_id=comp, vcn_id=vcn.id, is_enabled=True, display_name=IGW_NAME)).data
        igw = wait_state(lambda: net.get_internet_gateway(igw.id))
        log("Internet gateway created")

    rt = net.get_route_table(vcn.default_route_table_id).data
    if not any(r.destination == "0.0.0.0/0" for r in rt.route_rules):
        net.update_route_table(rt.id, oci.core.models.UpdateRouteTableDetails(route_rules=rt.route_rules + [
            oci.core.models.RouteRule(destination="0.0.0.0/0", destination_type="CIDR_BLOCK",
                                      network_entity_id=igw.id)]))
        log("Default route -> internet gateway")

    sl = net.get_security_list(vcn.default_security_list_id).data
    rules = list(sl.ingress_security_rules)
    have = {r.tcp_options.destination_port_range.min for r in rules
            if r.protocol == "6" and r.source == "0.0.0.0/0" and r.tcp_options and r.tcp_options.destination_port_range}
    added = []
    for port in OPEN_TCP_PORTS:
        if port not in have:
            rules.append(oci.core.models.IngressSecurityRule(
                protocol="6", source="0.0.0.0/0", source_type="CIDR_BLOCK",
                description=f"cfa tcp {port}",
                tcp_options=oci.core.models.TcpOptions(
                    destination_port_range=oci.core.models.PortRange(min=port, max=port))))
            added.append(port)
    if added:
        net.update_security_list(sl.id, oci.core.models.UpdateSecurityListDetails(ingress_security_rules=rules))
        log("Opened TCP ports:", added)

    subs = [s for s in net.list_subnets(comp, vcn_id=vcn.id).data
            if s.display_name == SUBNET_NAME and s.lifecycle_state == "AVAILABLE"]
    if subs:
        sub = subs[0]
    else:
        sub = net.create_subnet(oci.core.models.CreateSubnetDetails(
            compartment_id=comp, vcn_id=vcn.id, cidr_block="10.0.0.0/24", display_name=SUBNET_NAME,
            dns_label="cfasub", prohibit_public_ip_on_vnic=False,
            route_table_id=vcn.default_route_table_id,
            security_list_ids=[vcn.default_security_list_id])).data
        sub = wait_state(lambda: net.get_subnet(sub.id))
        log("Public subnet created")
    return sub


def find_image(compute, comp):
    imgs = compute.list_images(comp, operating_system="Canonical Ubuntu", operating_system_version="24.04",
                               shape=SHAPE, sort_by="TIMECREATED", sort_order="DESC").data
    imgs = [i for i in imgs if "Minimal" not in i.display_name] or imgs
    if not imgs:
        sys.exit("No Ubuntu 24.04 image for A1 found")
    log("Image:", imgs[0].display_name)
    return imgs[0]


def existing_instance(compute, comp):
    for i in compute.list_instances(comp, display_name=NAME).data:
        if i.lifecycle_state not in ("TERMINATED", "TERMINATING"):
            return i
    return None


def public_ip(compute, net, comp, inst):
    for att in compute.list_vnic_attachments(comp, instance_id=inst.id).data:
        if att.lifecycle_state == "ATTACHED":
            return net.get_vnic(att.vnic_id).data.public_ip
    return None


def report(compute, net, comp, inst):
    inst = wait_state(lambda: compute.get_instance(inst.id), ok=("RUNNING",), timeout=900)
    ip = None
    for _ in range(40):
        ip = public_ip(compute, net, comp, inst)
        if ip:
            break
        time.sleep(5)
    msg = f"SUCCESS {NAME} {inst.shape} AD={inst.availability_domain} public_ip={ip} id={inst.id}"
    log(msg)
    with open(STATE_FILE, "w") as f:
        f.write(msg + "\n")
    return ip


def try_launch(compute, comp, ad, image, subnet, ssh_key):
    details = oci.core.models.LaunchInstanceDetails(
        compartment_id=comp, availability_domain=ad, display_name=NAME, shape=SHAPE,
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(ocpus=OCPUS, memory_in_gbs=MEM_GB),
        source_details=oci.core.models.InstanceSourceViaImageDetails(image_id=image.id),
        create_vnic_details=oci.core.models.CreateVnicDetails(subnet_id=subnet.id, assign_public_ip=True),
        metadata={"ssh_authorized_keys": ssh_key})
    return compute.launch_instance(details).data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--setup-only", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=int, default=90, help="секунд между кругами")
    args = ap.parse_args()

    config = oci.config.from_file()
    oci.config.validate_config(config)
    comp = config["tenancy"]
    identity = oci.identity.IdentityClient(config)
    compute = oci.core.ComputeClient(config)
    net = oci.core.VirtualNetworkClient(config)

    log("Region:", config["region"])
    subnet = ensure_network(net, comp)
    if args.setup_only:
        return

    inst = existing_instance(compute, comp)
    if inst:
        log("Instance already exists:", inst.lifecycle_state)
        report(compute, net, comp, inst)
        return

    image = find_image(compute, comp)
    ads = [a.name for a in identity.list_availability_domains(comp).data]
    ssh_key = open(SSH_PUB).read().strip()
    attempt = 0
    while True:
        for ad in ads:
            if existing_instance(compute, comp):
                log("Instance appeared, stopping")
                report(compute, net, comp, existing_instance(compute, comp))
                return
            attempt += 1
            try:
                inst = try_launch(compute, comp, ad, image, subnet, ssh_key)
                log(f"Launched in {ad} (attempt {attempt}), waiting for RUNNING...")
                report(compute, net, comp, inst)
                return
            except oci.exceptions.ServiceError as e:
                text = f"{e.status} {e.code}: {e.message}"
                if "capacity" in e.message.lower() or e.status == 500:
                    log(f"#{attempt} {ad.split(':')[-1]}: no capacity")
                elif e.status == 429:
                    log(f"#{attempt}: rate limited, backing off")
                    time.sleep(120)
                elif e.code in ("LimitExceeded", "QuotaExceeded"):
                    sys.exit("STOP: limit exceeded (" + text + ") — nothing created")
                else:
                    log(f"#{attempt} {ad}: {text}")
            except (oci.exceptions.RequestException, OSError) as e:
                log(f"#{attempt}: network error {e!r}")
            time.sleep(5)
        if args.once:
            log("One round done, no capacity")
            return
        time.sleep(args.interval + random.randint(0, 30))


if __name__ == "__main__":
    main()
