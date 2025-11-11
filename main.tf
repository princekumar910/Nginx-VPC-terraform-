provider "aws" {
    region = "ap-south-1"
}

variable "ssh_key_path" {
  description = "value of ssh key path"
}
# step1 : Create a VPC
resource "aws_vpc" "Network_vpc" {
  cidr_block = "12.0.0.0/16"
  tags = {
    Name = "Network-vpc"
  }
}

# step2 : Create Subnets
# ==========================================================================
# PUblic Subnet
resource "aws_subnet" "network_public_subnet_1a" {
  vpc_id = aws_vpc.Network_vpc.id
  cidr_block = "12.0.0.0/24"
  map_public_ip_on_launch = true
  availability_zone = "ap-south-1a"
  tags = {
    Name = "Network-Public-Subnet-1a"
    Type = "Public"
  }
}

resource "aws_subnet" "network_public_subnet_1b" {
  vpc_id = aws_vpc.Network_vpc.id
  cidr_block = "12.0.1.0/24"
  map_public_ip_on_launch = true
  availability_zone = "ap-south-1b"
  tags = {
    Name = "Network-Public-Subnet-1b"
    Type = "Public"
  }
}

resource "aws_subnet" "network_public_subnet_1c" {
  vpc_id = aws_vpc.Network_vpc.id
  cidr_block = "12.0.2.0/24"
  map_public_ip_on_launch = true
  availability_zone = "ap-south-1c"
  tags = {
    Name = "Network-Public-Subnet-1c"
    Type = "Public"
  }
}


#  Private Subnet 
resource "aws_subnet" "network_private_subnet_1a" {
  vpc_id = aws_vpc.Network_vpc.id
  cidr_block = "12.0.3.0/24"
  map_public_ip_on_launch = false
  availability_zone = "ap-south-1a"
  tags = {
    Name = "Network-Private-Subnet-1a"
    Type = "Private"
  }
}
resource "aws_subnet" "network_private_subnet_1b" {
  vpc_id = aws_vpc.Network_vpc.id
  cidr_block = "12.0.4.0/24"
  map_public_ip_on_launch = false
  availability_zone = "ap-south-1b"
  tags = {
    Name = "Network-Private-Subnet-1b"
    Type = "Private"
  }
}

resource "aws_subnet" "network_private_subnet_1c" {
  vpc_id = aws_vpc.Network_vpc.id
  cidr_block = "12.0.5.0/24"
  map_public_ip_on_launch = false
  availability_zone = "ap-south-1c"
  tags = {
    Name = "Network-Private-Subnet-1c"
    Type = "Private"
  }
}


# step3 : Create Internet Gateway
# ===========================================================================
resource "aws_internet_gateway" "network_internet_gateway" {
  vpc_id = aws_vpc.Network_vpc.id
  tags = {
    Name = "Network-internet-gateway"
  }
}

# step4 : Create Route Tables and Associate with Subnets
# ============================================================================
# Public Route Table
resource "aws_route_table" "network_public_rt" {
  vpc_id = aws_vpc.Network_vpc.id
  
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.network_internet_gateway.id
  }
  tags = {
    Name = "Network-public-rt"
  }
}
resource "aws_route_table_association" "network_public_rt_association_1a" {
  subnet_id = aws_subnet.network_public_subnet_1a.id
  route_table_id = aws_route_table.network_public_rt.id
}
resource "aws_route_table_association" "network_public_rt_association_1b" {
  subnet_id = aws_subnet.network_public_subnet_1b.id
  route_table_id = aws_route_table.network_public_rt.id
}
resource "aws_route_table_association" "network_public_rt_association_1c" {
  subnet_id = aws_subnet.network_public_subnet_1c.id
  route_table_id = aws_route_table.network_public_rt.id
}
# Private Route Table and Association
resource "aws_route_table" "network_private_rt" {
    vpc_id = aws_vpc.Network_vpc.id
    tags = {
        Name = "Network-private-rt"
    }
  
}

resource "aws_route_table_association" "netowrk_private_rt_association_1a" {
  subnet_id = aws_subnet.network_private_subnet_1a.id
  route_table_id = aws_route_table.network_private_rt.id
}
resource "aws_route_table_association" "netowrk_private_rt_association_1b" {
  subnet_id = aws_subnet.network_private_subnet_1b.id
  route_table_id = aws_route_table.network_private_rt.id
}
resource "aws_route_table_association" "netowrk_private_rt_association_1c"{
  subnet_id = aws_subnet.network_private_subnet_1c.id
  route_table_id = aws_route_table.network_private_rt.id
}

# step5 : Create Security Group
# ==========================================================================
resource "aws_security_group" "nginx_sg" {
  vpc_id = aws_vpc.Network_vpc.id
  name = "nginx-security-group"
  description = "allow http and ssh traffic" 
  tags = {
    Name = "Nginx-sg"
  }
  ingress {
    from_port = 80
    to_port = 80
    protocol = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    from_port = 443
    to_port = 443
    protocol = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    from_port = 22
    to_port = 22
    protocol = "tcp" 
    cidr_blocks = ["12.0.0.0/16"]
  }
  egress {
    from_port = 0
    to_port = 0
    protocol = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "vpn_sg" {
  vpc_id = aws_vpc.Network_vpc.id
  name = "vpn-security-group"
  description = "allow vpn traffic" 
  tags = {
    Name = "vpn-sg"
  }
  ingress {
    from_port = 1194
    to_port = 1194
    protocol = "udp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    from_port = 22
    to_port = 22
    protocol = "tcp" 
    cidr_blocks = ["12.0.0.0/18"]
  }
   egress {
    from_port = 0
    to_port = 0
    protocol = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}


# Create Key Pair

resource "aws_key_pair" "prod-Nginx" {
  key_name = "Prod-Nginx-Key"
  public_key = file("${var.ssh_key_path}/prod_nginx/key.pub")
}

resource "aws_key_pair" "nonprod-Nginx" {
  key_name = "Nonprod-Nginx-Key"
  public_key = file("${var.ssh_key_path}/nonProd_nginx/key.pub")
}
resource "aws_key_pair" "prod-VPN" {
  key_name = "Prod-VPN-key"
  public_key = file("${var.ssh_key_path}/prod_vpn/key.pub")
  
}

resource "aws_key_pair" "nonprod-VPN" {
  key_name = "Nonprod-VPN-key"
  public_key = file("${var.ssh_key_path}/nonProd_vpn/key.pub")
}

# step6 : Create EC2 Instance
# ===========================================================================
#AMI 
data "aws_ami" "ubuntu" {
  most_recent = true

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd/ubuntu-jammy-22.04-arm64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  owners = ["099720109477"] # Canonical
}


# Prod Nginx Server
resource "aws_instance" "prod_nginx_instance" {
  ami = data.aws_ami.ubuntu.id 
  instance_type = "t4g.small"
  subnet_id = aws_subnet.network_public_subnet_1a.id
  vpc_security_group_ids = [aws_security_group.nginx_sg.id]
  key_name = aws_key_pair.prod-Nginx.key_name
  availability_zone = "ap-south-1a"
  tags = {
    Name = "Prod-Nginx-New"
    env = "Prod"
  }
  root_block_device {
    volume_size = 15
    volume_type = "gp3"
    delete_on_termination = false
    encrypted = true
    tags = {
      Name = "Prod-Nginx-Root-Volume"
    }
  }
}

# Non-prod Nginx Server
resource "aws_instance" "nonprod_nginx_instance" {
  ami = data.aws_ami.ubuntu.id
  instance_type = "t4g.small"
  subnet_id = aws_subnet.network_public_subnet_1a.id
  vpc_security_group_ids = [aws_security_group.nginx_sg.id]
  key_name = aws_key_pair.nonprod-Nginx.key_name
  availability_zone = "ap-south-1a"
  tags = {
    Name = "Nonprod-Nginx-New"
    env = "NonProd"
  }
  root_block_device {
    volume_size = 15
    volume_type = "gp3"
    delete_on_termination = false
    encrypted = true
    tags = {
      Name = "Nonprod-Nginx-Root-Volume"
    }
  }
}


#  Prod VPN Server
resource "aws_instance" "prod_vpn_instance" {
  ami = data.aws_ami.ubuntu.id
  instance_type = "t4g.micro"
  subnet_id = aws_subnet.network_public_subnet_1a.id
  vpc_security_group_ids = [aws_security_group.vpn_sg.id]
  key_name = aws_key_pair.prod-VPN.key_name
  availability_zone = "ap-south-1a"
  tags = {
    Name = "Prod-VPN-New",
    env = "Prod"
  }
  root_block_device {
    volume_size = 10
    volume_type = "gp3"
    delete_on_termination = false
    encrypted = true
    tags = {
      Name = "Prod-VPN-Root-Volume"
    }
  }
}

resource "aws_instance" "nonprod_vpn_instance" {
   ami = data.aws_ami.ubuntu.id
  instance_type = "t4g.micro"
  subnet_id = aws_subnet.network_public_subnet_1a.id
  vpc_security_group_ids = [aws_security_group.vpn_sg.id]
  key_name = aws_key_pair.nonprod-VPN.key_name
  availability_zone = "ap-south-1a"
  tags = {
    Name = "Nonprod-VPN-New",
    env = "NonProd"
  }
  root_block_device {
    volume_size = 10
    volume_type = "gp3"
    delete_on_termination = false
    encrypted = true
    tags = {
      Name = "Nonprod-VPN-Root-Volume"
    }
  }
}

# ==========================================================================
# step7 : attach elastic ip to the server

# resource "aws_eip" "nonprod_nginx_eip" {
#   # instance = aws_instance.nonprod_nginx_instance.id
#   # domain = "vpc"
#   id = "eipalloc-063322d07e11635f0"
#   tags = {
#     Name = "Nonprod-Nginx-EIP"
#   }
# }
# resource "aws_eip" "prod_nginx_eip" {
#   # instance = aws_instance.prod_nginx_instance.id
#   # domain = "vpc"
#   id = "eipalloc-079f330a41b542965"
#   tags = {
#     Name = "Prod-Nginx-EIP"
#   }
# }
# resource "aws_eip" "nonprod_vpn_eip" {
#   # instance = aws_instance.nonprod_vpn_instance.id
#   # domain = "vpc"
#   id = "eipalloc-00756e8d2180c1fd2"
#   tags = {
#     Name = "Nonprod-VPN-EIP"
#   }
# }

# resource "aws_eip" "prod_vpn_eip" {
#   # instance = aws_instance.prod_vpn_instance.id
#   # domain = "vpc"
#   id = "eipalloc-0d00e605235555580"
#   tags = {
#     Name = "Prod-VPN-EIP"
#   } 
# }

data "aws_eip" "nonprod_nginx_eip" {
  id = "eipalloc-063322d07e11635f0"
}

data "aws_eip" "prod_nginx_eip" {
  id = "eipalloc-079f330a41b542965"
}

data "aws_eip" "nonprod_vpn_eip" {
  id = "eipalloc-00756e8d2180c1fd2"
}

data "aws_eip" "prod_vpn_eip" {
  id = "eipalloc-0d00e605235555580"
}


resource "aws_eip_association" "prod_nginx_eip_association" {
  instance_id = aws_instance.prod_nginx_instance.id
  allocation_id = data.aws_eip.prod_nginx_eip.id 
  
}
resource "aws_eip_association" "nonprod_nginx_eip_association" {
  instance_id = aws_instance.nonprod_nginx_instance.id
  allocation_id = data.aws_eip.nonprod_nginx_eip.id 
}
resource "aws_eip_association" "prod_vpn_eip_association" {
  instance_id = aws_instance.prod_vpn_instance.id
  allocation_id = data.aws_eip.prod_vpn_eip.id
  
}
resource "aws_eip_association" "nonprod_vpn_eip_association" {
  instance_id = aws_instance.nonprod_vpn_instance.id
  allocation_id = data.aws_eip.nonprod_vpn_eip.id
}
# # assign elastic ip to the instances
# resource "aws_eip_association" "prod_nginx_eip_association" {
#   instance_id = aws_instance.prod_nginx_instance.id
#   allocation_id = aws_eip.prod_nginx_eip.id 
# }
# resource "aws_eip_association" "nonprod_nginx_eip_association" {
#   instance_id = aws_instance.nonprod_nginx_instance.id
#   allocation_id = aws_eip.nonprod_nginx_eip.id 
# }
# resource "aws_eip_association" "prod_vpn_eip_association" {
#   instance_id = aws_instance.prod_vpn_instance.id
#   allocation_id = aws_eip.prod_vpn_eip.id
# }
# resource "aws_eip_association" "nonprod_vpn_eip_association" {
#   instance_id = aws_instance.nonprod_vpn_instance.id
#   allocation_id = aws_eip.nonprod_vpn_eip.id
# }
# ==========================================================================
# Outputs
output "prod_nginx_instance_public_ip" {
  value = aws_instance.prod_nginx_instance.public_ip
}
output "nonprod_nginx_instance_public_ip" {
  value = aws_instance.nonprod_nginx_instance.public_ip
}
output "prod_vpn_instance_public_ip" {
  value = aws_instance.prod_vpn_instance.public_ip
}
output "nonprod_vpn_instance_public_ip" {
  value = aws_instance.nonprod_vpn_instance.public_ip
}
output "aws_vpc_id" {
  value = aws_vpc.Network_vpc.id
}
