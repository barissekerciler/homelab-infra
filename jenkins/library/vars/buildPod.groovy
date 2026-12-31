// The build pod (resources/build-pod.yaml) of the image
// ghcr.io/barissekerciler/<image>, with a repository's own containers, a YAML list.
String call(String image, String containers = null) {
    String pod = libraryResource('build-pod.yaml').replace('IMAGE_NAME', image)
    // stripTrailing: Java's stripIndent counts the line of the closing quotes too.
    return containers ? pod + containers.stripTrailing().stripIndent().indent(4) : pod
}
