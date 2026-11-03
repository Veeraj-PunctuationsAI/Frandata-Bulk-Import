# Use an official Node.js runtime as the base image
FROM node:20 AS build-stage

# Set the working directory in the container
WORKDIR /app

# Copy package.json to the working directory
COPY package.json ./

# Install dependencies
RUN npm install

# Copy the rest of the application code to the working directory
COPY . .

# Build the Vue.js application
RUN npm run build

# Use a lightweight Node.js runtime as the production image
FROM nginx:alpine

# Create the proxy_params file
RUN echo 'proxy_set_header Host $host;' > /etc/nginx/proxy_params && \
    echo 'proxy_set_header X-Real-IP $remote_addr;' >> /etc/nginx/proxy_params && \
    echo 'proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;' >> /etc/nginx/proxy_params && \
    echo 'proxy_set_header X-Forwarded-Proto $scheme;' >> /etc/nginx/proxy_params

COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy the built Vue.js app from the build stage to the nginx public directory
COPY --from=build-stage /app/dist /usr/share/nginx/html



# Start nginx
CMD ["nginx", "-g", "daemon off;"]

# Expose port 80
EXPOSE 80