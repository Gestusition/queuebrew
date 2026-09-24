FROM golang:1.24-alpine AS build
WORKDIR /app
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -o /queuebrew-api .

FROM alpine:3.21
RUN apk add --no-cache ca-certificates tzdata
COPY --from=build /queuebrew-api /queuebrew-api
EXPOSE 8080
CMD ["/queuebrew-api"]
