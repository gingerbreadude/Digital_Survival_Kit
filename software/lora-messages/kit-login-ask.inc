include /etc/nginx/kit-login-who.inc;
proxy_set_header X-Kit-Method $request_method;
proxy_set_header X-Kit-Uri $request_uri;
proxy_set_header Content-Length "";
proxy_pass_request_body off;
proxy_method GET;
client_max_body_size 0;      # Only asks, and never gets the body. Without this, every upload over 1 MB would be refused here
