import { defineConfig } from "vite";
import { resolve } from "path";

export default defineConfig({

  server: {
    proxy: {
      "/api": "http://localhost:8000",
      "/resources": "http://localhost:8000",
      "/debug": "http://localhost:8000",
      "/view": "http://localhost:8000",
      "/admin": "http://localhost:8000",
      "/director": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true }
    }
  },

  build: {

    rollupOptions: {

      input: {

        main:
          resolve(__dirname, "index.html"),

        editor:
          resolve(__dirname, "editor.html"),

        definitions:
          resolve(__dirname, "definitions.html"),

        floorplan:
          resolve(__dirname, "floorplan.html"),

        meshbank:
          resolve(__dirname, "meshbank.html"),

        animbank:
          resolve(__dirname, "animbank.html"),

        social_debug:
          resolve(__dirname, "social_debug.html"),

        character_creator:
          resolve(__dirname, "character_creator.html"),

        spawn:
          resolve(__dirname, "spawn.html"),

        operator_view:
          resolve(__dirname, "operator_view.html"),

        mentality_preview:
          resolve(__dirname, "mentality_preview.html"),

        vr_test:
          resolve(__dirname, "vr_test.html"),

        behaviour:
          resolve(__dirname, "behaviour.html"),

        panels:
          resolve(__dirname, "panels.html"),

        llm_debug:
          resolve(__dirname, "llm_debug.html"),

        prompt_editor:
          resolve(__dirname, "prompt_editor.html"),

        ws_debug:
          resolve(__dirname, "ws_debug.html"),

        clothing_fitter:
          resolve(__dirname, "clothing_fitter.html"),

        conversations:
          resolve(__dirname, "conversations.html")
      }
    }
  }
});
