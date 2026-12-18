    .text
    .globl _p_AcceptEx
_p_AcceptEx:
    jmp *_g_real+0
    .globl _p_EnumProtocolsA
_p_EnumProtocolsA:
    jmp *_g_real+4
    .globl _p_EnumProtocolsW
_p_EnumProtocolsW:
    jmp *_g_real+8
    .globl _p_GetAcceptExSockaddrs
_p_GetAcceptExSockaddrs:
    jmp *_g_real+12
    .globl _p_GetAddressByNameA
_p_GetAddressByNameA:
    jmp *_g_real+16
    .globl _p_GetAddressByNameW
_p_GetAddressByNameW:
    jmp *_g_real+20
    .globl _p_GetNameByTypeA
_p_GetNameByTypeA:
    jmp *_g_real+24
    .globl _p_GetNameByTypeW
_p_GetNameByTypeW:
    jmp *_g_real+28
    .globl _p_GetServiceA
_p_GetServiceA:
    jmp *_g_real+32
    .globl _p_GetServiceW
_p_GetServiceW:
    jmp *_g_real+36
    .globl _p_GetTypeByNameA
_p_GetTypeByNameA:
    jmp *_g_real+40
    .globl _p_GetTypeByNameW
_p_GetTypeByNameW:
    jmp *_g_real+44
    .globl _p_MigrateWinsockConfiguration
_p_MigrateWinsockConfiguration:
    jmp *_g_real+48
    .globl _p_NPLoadNameSpaces
_p_NPLoadNameSpaces:
    jmp *_g_real+52
    .globl _p_SetServiceA
_p_SetServiceA:
    jmp *_g_real+56
    .globl _p_SetServiceW
_p_SetServiceW:
    jmp *_g_real+60
    .globl _p_TransmitFile
_p_TransmitFile:
    jmp *_g_real+64
    .globl _p_WEP
_p_WEP:
    jmp *_g_real+68
    .globl _p_WSAAsyncGetHostByAddr
_p_WSAAsyncGetHostByAddr:
    jmp *_g_real+72
    .globl _p_WSAAsyncGetHostByName
_p_WSAAsyncGetHostByName:
    jmp *_g_real+76
    .globl _p_WSAAsyncGetProtoByName
_p_WSAAsyncGetProtoByName:
    jmp *_g_real+80
    .globl _p_WSAAsyncGetProtoByNumber
_p_WSAAsyncGetProtoByNumber:
    jmp *_g_real+84
    .globl _p_WSAAsyncGetServByName
_p_WSAAsyncGetServByName:
    jmp *_g_real+88
    .globl _p_WSAAsyncGetServByPort
_p_WSAAsyncGetServByPort:
    jmp *_g_real+92
    .globl _p_WSAAsyncSelect
_p_WSAAsyncSelect:
    jmp *_g_real+96
    .globl _p_WSACancelAsyncRequest
_p_WSACancelAsyncRequest:
    jmp *_g_real+100
    .globl _p_WSACancelBlockingCall
_p_WSACancelBlockingCall:
    jmp *_g_real+104
    .globl _p_WSACleanup
_p_WSACleanup:
    jmp *_g_real+108
    .globl _p_WSAGetLastError
_p_WSAGetLastError:
    jmp *_g_real+112
    .globl _p_WSAIsBlocking
_p_WSAIsBlocking:
    jmp *_g_real+116
    .globl _p_WSARecvEx
_p_WSARecvEx:
    jmp *_g_real+120
    .globl _p_WSASetBlockingHook
_p_WSASetBlockingHook:
    jmp *_g_real+124
    .globl _p_WSASetLastError
_p_WSASetLastError:
    jmp *_g_real+128
    .globl _p_WSAStartup
_p_WSAStartup:
    jmp *_g_real+132
    .globl _p_WSAUnhookBlockingHook
_p_WSAUnhookBlockingHook:
    jmp *_g_real+136
    .globl _p_WSApSetPostRoutine
_p_WSApSetPostRoutine:
    jmp *_g_real+140
    .globl _p___WSAFDIsSet
_p___WSAFDIsSet:
    jmp *_g_real+144
    .globl _p_accept
_p_accept:
    jmp *_g_real+148
    .globl _p_bind
_p_bind:
    jmp *_g_real+152
    .globl _p_closesocket
_p_closesocket:
    jmp *_g_real+156
    .globl _p_dn_expand
_p_dn_expand:
    jmp *_g_real+160
    .globl _p_gethostbyaddr
_p_gethostbyaddr:
    jmp *_g_real+164
    .globl _p_gethostbyname
_p_gethostbyname:
    jmp *_g_real+168
    .globl _p_gethostname
_p_gethostname:
    jmp *_g_real+172
    .globl _p_getnetbyname
_p_getnetbyname:
    jmp *_g_real+176
    .globl _p_getpeername
_p_getpeername:
    jmp *_g_real+180
    .globl _p_getprotobyname
_p_getprotobyname:
    jmp *_g_real+184
    .globl _p_getprotobynumber
_p_getprotobynumber:
    jmp *_g_real+188
    .globl _p_getservbyname
_p_getservbyname:
    jmp *_g_real+192
    .globl _p_getservbyport
_p_getservbyport:
    jmp *_g_real+196
    .globl _p_getsockname
_p_getsockname:
    jmp *_g_real+200
    .globl _p_getsockopt
_p_getsockopt:
    jmp *_g_real+204
    .globl _p_htonl
_p_htonl:
    jmp *_g_real+208
    .globl _p_htons
_p_htons:
    jmp *_g_real+212
    .globl _p_inet_addr
_p_inet_addr:
    jmp *_g_real+216
    .globl _p_inet_network
_p_inet_network:
    jmp *_g_real+220
    .globl _p_inet_ntoa
_p_inet_ntoa:
    jmp *_g_real+224
    .globl _p_ioctlsocket
_p_ioctlsocket:
    jmp *_g_real+228
    .globl _p_listen
_p_listen:
    jmp *_g_real+232
    .globl _p_ntohl
_p_ntohl:
    jmp *_g_real+236
    .globl _p_ntohs
_p_ntohs:
    jmp *_g_real+240
    .globl _p_rcmd
_p_rcmd:
    jmp *_g_real+244
    .globl _p_recv
_p_recv:
    jmp *_g_real+248
    .globl _p_recvfrom
_p_recvfrom:
    jmp *_g_real+252
    .globl _p_rexec
_p_rexec:
    jmp *_g_real+256
    .globl _p_rresvport
_p_rresvport:
    jmp *_g_real+260
    .globl _p_s_perror
_p_s_perror:
    jmp *_g_real+264
    .globl _p_select
_p_select:
    jmp *_g_real+268
    .globl _p_send
_p_send:
    jmp *_g_real+272
    .globl _p_sendto
_p_sendto:
    jmp *_g_real+276
    .globl _p_sethostname
_p_sethostname:
    jmp *_g_real+280
    .globl _p_setsockopt
_p_setsockopt:
    jmp *_g_real+284
    .globl _p_shutdown
_p_shutdown:
    jmp *_g_real+288
    .globl _p_socket
_p_socket:
    jmp *_g_real+292
    .data
    .globl _g_real
_g_real:
    .fill 74,4,0
