proxy_set_header X-Kit-Client $remote_addr;
proxy_set_header X-Kit-Server $server_addr;
proxy_set_header X-Kit-Host $http_host;
proxy_set_header X-Kit-Scheme $scheme;
proxy_set_header X-Kit-Admin "";
proxy_set_header Authorization "";
proxy_set_header Accept-Encoding "";
