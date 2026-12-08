# The image starts uWSGI, and so ffmpeg, through `su -`, which keeps only the
# variables its entrypoint lists: the login shell reads the VPS proxy here.
export http_proxy=http://10.13.13.1:8888
export https_proxy=http://10.13.13.1:8888
export no_proxy=localhost,127.0.0.1,dispatcharr,.svc,.cluster.local,10.42.0.0/16,10.43.0.0/16
