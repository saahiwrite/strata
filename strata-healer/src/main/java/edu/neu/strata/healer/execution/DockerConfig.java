package edu.neu.strata.healer.execution;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import com.github.dockerjava.api.DockerClient;
import com.github.dockerjava.core.DefaultDockerClientConfig;
import com.github.dockerjava.core.DockerClientImpl;
import com.github.dockerjava.httpclient5.ApacheDockerHttpClient;

/**
 * Builds the {@link DockerClient} that the actions use.
 */
@Configuration
public class DockerConfig {

    // picks up DOCKER_HOST from the environment if it is set
    @Bean
    public DockerClient dockerClient() {
        DefaultDockerClientConfig config = DefaultDockerClientConfig.createDefaultConfigBuilder().build();
        ApacheDockerHttpClient httpClient = new ApacheDockerHttpClient.Builder()
                .dockerHost(config.getDockerHost())
                .sslConfig(config.getSSLConfig())
                .build();
        // a new connection per call: docker-proxy drops idle ones (see FreshConnectionDockerHttpClient)
        return DockerClientImpl.getInstance(config, new FreshConnectionDockerHttpClient(httpClient));
    }
}
