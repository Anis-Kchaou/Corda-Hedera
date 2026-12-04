package com.template.webserver;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/**
 * Seul le middleware, qui connaît le secret partagé, peut appeler le pont.
 * Toute requête sans en-tête X-Bridge-Key valide reçoit 401.
 */
@Component
public class BridgeApiKeyFilter extends OncePerRequestFilter {

    static final String HEADER = "X-Bridge-Key";

    private final byte[] expected;

    public BridgeApiKeyFilter(@Value("${app.bridge-api-key:${CORDA_BRIDGE_API_KEY:}}") String apiKey) {
        if (apiKey == null || apiKey.length() < 32) {
            throw new IllegalStateException(
                    "CORDA_BRIDGE_API_KEY manquant ou trop court (32 caractères minimum)");
        }
        this.expected = apiKey.getBytes(StandardCharsets.UTF_8);
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain chain) throws ServletException, IOException {
        String provided = request.getHeader(HEADER);
        if (provided == null
                || !MessageDigest.isEqual(expected, provided.getBytes(StandardCharsets.UTF_8))) {
            response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
            response.setContentType("application/json");
            response.getWriter().write("{\"error\":\"Cle du pont absente ou invalide\"}");
            return;
        }
        chain.doFilter(request, response);
    }
}
